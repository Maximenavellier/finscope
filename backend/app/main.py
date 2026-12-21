import gc
import logging
import os
import threading
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.database import SessionLocal, get_db, init_db
from app.routers import portfolio, screener, search, stocks, system, watchlist
from app.schemas.market import HealthResponse
from app.services.market_data import market_data_service, seed_assets_metadata
from app.services.screener_service import query_screener

logger = logging.getLogger(__name__)


def _warmup_startup_caches() -> None:
    """Lightweight delayed startup warmup (FX + DB screener) to avoid boot RAM/CPU spikes on 512MB Render."""
    try:
        time.sleep(3.0)
        with SessionLocal() as db:
            market_data_service.get_eurusd_rate(db, refresh=False)
            query_screener(db, page=1, page_size=50)
        gc.collect()
        logger.info("FinScope lightweight startup warmup complete.")
    except Exception as exc:
        logger.debug("Startup warmup skipped/partial: %s", exc)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    with SessionLocal() as db:
        seed_assets_metadata(db)
    if not os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("FINSCOPE_DISABLE_WARMUP") != "1":
        threading.Thread(target=_warmup_startup_caches, name="finscope-warmup", daemon=True).start()
    yield


app = FastAPI(
    title="FinScope API",
    version="0.1.0",
    description="Personal fundamental analysis and investment decision platform backend.",
    lifespan=lifespan,
)


@app.middleware("http")
async def optional_pin_middleware(request: Request, call_next):
    settings = get_settings()
    if (
        settings.APP_PIN
        and request.method != "OPTIONS"
        and request.url.path.startswith("/api/")
        and request.url.path != "/api/health"
    ):
        provided_pin = request.headers.get("X-App-Pin", "")
        if provided_pin != settings.APP_PIN:
            return JSONResponse(status_code=401, content={"detail": "Invalid or missing X-App-Pin"})
    return await call_next(request)


# Register CORSMiddleware after optional_pin_middleware so CORS wraps all responses including 401
settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1000)

app.include_router(search.router)
app.include_router(stocks.router)
app.include_router(portfolio.router)
app.include_router(watchlist.router)
app.include_router(screener.router)
app.include_router(system.router)


@app.api_route("/api/health", methods=["GET", "HEAD"], tags=["system"])
async def api_health_check():
    """Ultra-lightweight async healthcheck for Render & UptimeRobot GET/HEAD (exempt from APP_PIN)."""
    return {"status": "ok"}


@app.get("/api/auth/verify", tags=["system"])
def verify_pin():
    """Validate X-App-Pin header when APP_PIN is configured."""
    return {"authenticated": True}


@app.get("/health", response_model=HealthResponse, tags=["system"])
def health_check(db: Session = Depends(get_db)):
    current_settings = get_settings()
    db_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"

    return {
        "status": "ok" if db_status == "ok" else "degraded",
        "db": db_status,
        "finnhub_configured": bool(current_settings.FINNHUB_API_KEY),
        "fmp_configured": bool(current_settings.FMP_API_KEY),
        "pin_enabled": bool(current_settings.APP_PIN),
    }

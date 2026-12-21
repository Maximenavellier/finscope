from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from app.config import Settings, get_settings
from app.db.database import Base, create_db_engine, normalize_database_url
from app.main import app


def test_normalize_database_url_for_supabase_and_sqlite():
    assert normalize_database_url("sqlite:///./finscope.db") == "sqlite:///./finscope.db"

    pooler_url = "postgres://postgres.abc:secret@aws-0-eu-west-3.pooler.supabase.com:6543/postgres"
    assert (
        normalize_database_url(pooler_url)
        == "postgresql+psycopg://postgres.abc:secret@aws-0-eu-west-3.pooler.supabase.com:6543/postgres?sslmode=require"
    )

    direct_url = "postgresql://postgres:secret@db.xyz.supabase.co:5432/postgres"
    assert (
        normalize_database_url(direct_url)
        == "postgresql+psycopg://postgres:secret@db.xyz.supabase.co:5432/postgres?sslmode=require"
    )

    local_pg = "postgresql://postgres:secret@localhost:5432/finscope"
    assert normalize_database_url(local_pg) == "postgresql+psycopg://postgres:secret@localhost:5432/finscope"

    explicit_ssl = "postgresql://postgres:secret@db.xyz.supabase.co:5432/postgres?sslmode=verify-full"
    assert (
        normalize_database_url(explicit_ssl)
        == "postgresql+psycopg://postgres:secret@db.xyz.supabase.co:5432/postgres?sslmode=verify-full"
    )


def test_create_db_engine_postgres_and_sqlite():
    pg_engine = create_db_engine("postgres://user:pass@aws-0-eu-west-3.pooler.supabase.com:6543/postgres")
    assert pg_engine.dialect.name == "postgresql"
    assert pg_engine.dialect.driver == "psycopg"
    pg_engine.dispose()

    sq_engine = create_db_engine("sqlite:///:memory:")
    assert sq_engine.dialect.name == "sqlite"
    sq_engine.dispose()


def test_init_db_metadata_tables_complete():
    from app.db import models  # noqa: F401

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    tables = set(inspect(engine).get_table_names())
    expected = {
        "assets",
        "market_cache",
        "portfolio_positions",
        "portfolio_sales",
        "portfolio_lots",
        "watchlist_items",
        "peer_overrides",
        "user_settings",
    }
    assert expected.issubset(tables)
    engine.dispose()


def test_cors_origins_merges_frontend_url():
    s = Settings(
        CORS_ORIGINS="http://localhost:3000, http://127.0.0.1:3000/",
        FRONTEND_URL="https://finscope-prod.vercel.app/, http://localhost:3000",
    )
    assert s.cors_origins_list == [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "https://finscope-prod.vercel.app",
    ]


def test_api_health_exempt_and_pin_verify(monkeypatch):
    monkeypatch.setenv("APP_PIN", "9876")
    get_settings.cache_clear()
    try:
        with TestClient(app) as client:
            health_res = client.get("/api/health")
            assert health_res.status_code == 200
            assert health_res.json() == {"status": "ok"}

            health_head = client.head("/api/health")
            assert health_head.status_code == 200

            missing_pin = client.get("/api/auth/verify")
            assert missing_pin.status_code == 401

            wrong_pin = client.get("/api/auth/verify", headers={"X-App-Pin": "0000"})
            assert wrong_pin.status_code == 401

            ok_pin = client.get("/api/auth/verify", headers={"X-App-Pin": "9876"})
            assert ok_pin.status_code == 200
            assert ok_pin.json() == {"authenticated": True}
    finally:
        monkeypatch.delenv("APP_PIN", raising=False)
        get_settings.cache_clear()


def test_api_verify_allows_empty_pin(monkeypatch):
    monkeypatch.setenv("APP_PIN", "")
    get_settings.cache_clear()
    try:
        with TestClient(app) as client:
            res = client.get("/api/auth/verify")
            assert res.status_code == 200
            assert res.json() == {"authenticated": True}
    finally:
        get_settings.cache_clear()


def test_targeted_sec_companyfacts_parser_matches_full_json():
    import json
    from app.services.sec_edgar import (
        extract_financials_from_companyfacts,
        parse_targeted_companyfacts_json,
    )

    huge_unused = {
        f"UnusedTag{i}": {
            "label": "Revenues mention in description",
            "description": '"Revenues": {"not": "a real tag"} ' + ("x" * 2000),
            "units": {"USD": [{"val": i}]},
        }
        for i in range(300)
    }
    raw_obj = {
        "cik": 123456,
        "facts": {
            "dei": {
                "EntityCommonStockSharesOutstanding": {
                    "units": {
                        "shares": [
                            {"form": "10-K", "end": "2025-12-31", "filed": "2026-02-15", "val": 100.0},
                        ]
                    }
                }
            },
            "us-gaap": {
                **huge_unused,
                "Revenues": {
                    "units": {
                        "USD": [
                            {
                                "form": "10-K",
                                "start": "2025-01-01",
                                "end": "2025-12-31",
                                "filed": "2026-02-15",
                                "val": 500.0,
                            }
                        ]
                    }
                },
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            {
                                "form": "10-K",
                                "start": "2025-01-01",
                                "end": "2025-12-31",
                                "filed": "2026-02-15",
                                "val": 125.0,
                            }
                        ]
                    }
                },
            },
        },
    }
    raw_text = json.dumps(raw_obj)
    assert len(raw_text) > 512_000
    targeted = parse_targeted_companyfacts_json(raw_text)
    assert "UnusedTag0" not in targeted["facts"]["us-gaap"]
    assert extract_financials_from_companyfacts(targeted) == extract_financials_from_companyfacts(raw_obj)


def test_compact_price_points_preserves_last_10y_daily_and_splits():
    from datetime import date, timedelta
    from app.services.market_data import market_data_service

    # 40 years of business-like dates (~10,000 points)
    start = date(1986, 1, 2)
    pts = []
    cur = start
    for i in range(10_500):
        pts.append({"date": cur.isoformat(), "close": 10.0 + i * 0.01})
        cur += timedelta(days=1 if cur.weekday() < 4 else (7 - cur.weekday()))
    splits = [{"date": "1995-06-15", "ratio": 2.0}]
    # Ensure split date exists in pts
    pts_by_d = {p["date"]: p for p in pts}
    split_d = next(d for d in sorted(pts_by_d) if d >= "1995-06-15")
    splits = [{"date": split_d, "ratio": 2.0}]

    compacted = market_data_service._compact_price_points(pts, splits)
    assert len(compacted) < 4200
    assert compacted[0]["date"] == pts[0]["date"]
    assert compacted[-1]["date"] == pts[-1]["date"]
    assert any(p["date"] == split_d for p in compacted)
    # Last 10 years daily points strictly preserved
    cutoff = (date.fromisoformat(pts[-1]["date"]) - timedelta(days=3660)).isoformat()
    orig_recent = [p for p in pts if p["date"] >= cutoff]
    comp_recent = [p for p in compacted if p["date"] >= cutoff]
    assert comp_recent == orig_recent


def test_cache_service_enforces_l1_byte_budget(db_session):
    from app.services.cache_service import CacheService

    svc = CacheService()
    svc.MAX_L1_BYTES = 50_000
    svc.MAX_L1_ENTRY_BYTES = 25_000

    # Oversized single entry should skip L1 but still read from DB L2
    huge = {"points": [{"date": "2026-01-01", "close": 1.0}] * 200}  # ~65KB est > 25KB cap
    svc.set(db_session, "prices:HUGE:MAX", "prices", huge)
    assert len(svc._l1) == 0
    assert svc.get(db_session, "prices:HUGE:MAX") is not None
    assert len(svc._l1) == 0

    # Multiple medium entries evict LRU to respect MAX_L1_BYTES
    for i in range(10):
        med = {"points": [{"date": "2026-01-01", "close": float(i)}] * 40}  # ~13.8KB est each
        svc.set(db_session, f"prices:MED{i}:MAX", "prices", med)
    assert svc._l1_bytes <= svc.MAX_L1_BYTES
    assert len(svc._l1) <= 4

from collections.abc import Generator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def normalize_database_url(url: str) -> str:
    """Normalize Postgres URLs (Supabase/Render) for psycopg v3 and enforce SSL on remote hosts."""
    trimmed = url.strip()
    if trimmed.startswith("postgres://"):
        trimmed = "postgresql+psycopg://" + trimmed[len("postgres://"):]
    elif trimmed.startswith("postgresql://") and not trimmed.startswith("postgresql+"):
        trimmed = "postgresql+psycopg://" + trimmed[len("postgresql://"):]

    if trimmed.startswith("postgresql+psycopg://"):
        parsed = urlsplit(trimmed)
        host = (parsed.hostname or "").lower()
        is_local = host in {"", "localhost", "127.0.0.1", "::1"}
        query_params = parse_qsl(parsed.query, keep_blank_values=True)
        has_sslmode = any(k.lower() == "sslmode" for k, _ in query_params)
        if not is_local and not has_sslmode:
            query_params.append(("sslmode", "require"))
            trimmed = urlunsplit(
                (parsed.scheme, parsed.netloc, parsed.path, urlencode(query_params), parsed.fragment)
            )
    return trimmed


class Base(DeclarativeBase):
    pass


def create_db_engine(database_url: str | None = None):
    settings = get_settings()
    raw_url = database_url or settings.DATABASE_URL
    normalized_url = normalize_database_url(raw_url)
    kwargs: dict = {"pool_pre_ping": True}
    if normalized_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 15}
    elif normalized_url.startswith("postgresql"):
        # Disable server-side prepared statements for Supabase/PgBouncer Transaction Poolers
        # Keep connection pool lean for 512MB Render free-tier containers
        kwargs["connect_args"] = {"prepare_threshold": None}
        kwargs["pool_size"] = 3
        kwargs["max_overflow"] = 4
        kwargs["pool_timeout"] = 15
        kwargs["pool_recycle"] = 300
    return create_engine(normalized_url, **kwargs)


engine = create_db_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    # Ensure all ORM models are registered on Base.metadata before create_all
    from app.db import models  # noqa: F401

    Base.metadata.create_all(bind=engine)

    # Safe additive migrations for existing SQLite / PostgreSQL deployments
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())
    if "assets" in table_names:
        asset_cols = {col["name"] for col in inspector.get_columns("assets")}
        with engine.begin() as conn:
            if "cycle_peak_warning" not in asset_cols:
                conn.execute(text("ALTER TABLE assets ADD COLUMN cycle_peak_warning BOOLEAN NOT NULL DEFAULT FALSE"))
            if "cycle_peak_reason" not in asset_cols:
                conn.execute(text("ALTER TABLE assets ADD COLUMN cycle_peak_reason VARCHAR(255)"))
    if "portfolio_positions" in table_names:
        existing_cols = {col["name"] for col in inspector.get_columns("portfolio_positions")}
        with engine.begin() as conn:
            if "purchase_date" not in existing_cols:
                conn.execute(text("ALTER TABLE portfolio_positions ADD COLUMN purchase_date VARCHAR(16)"))
            if "asset_type_override" not in existing_cols:
                conn.execute(text("ALTER TABLE portfolio_positions ADD COLUMN asset_type_override VARCHAR(16)"))
            if "fees_eur" not in existing_cols:
                conn.execute(text("ALTER TABLE portfolio_positions ADD COLUMN fees_eur FLOAT NOT NULL DEFAULT 0"))
    if "portfolio_lots" in table_names:
        lot_cols = {col["name"] for col in inspector.get_columns("portfolio_lots")}
        with engine.begin() as conn:
            if "fees_eur" not in lot_cols:
                conn.execute(text("ALTER TABLE portfolio_lots ADD COLUMN fees_eur FLOAT NOT NULL DEFAULT 0"))

    # Enforce PostgreSQL Row-Level Security (RLS) on all managed tables so Supabase PostgREST anon access is blocked
    # while backend direct postgres connections remain unaffected.
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            for tbl in sorted(Base.metadata.tables.keys()):
                conn.execute(text(f'ALTER TABLE public."{tbl}" ENABLE ROW LEVEL SECURITY'))

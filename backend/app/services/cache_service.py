import threading
import time
import weakref
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import MarketCache
from app.utils.math_utils import ensure_utc, sanitize_for_json, utc_now

_sqlite_write_lock = threading.RLock()
_active_cache_services: weakref.WeakSet["CacheService"] = weakref.WeakSet()


def _is_sqlite_session(db: Session) -> bool:
    try:
        bind = db.get_bind()
        return getattr(getattr(bind, "dialect", None), "name", "") == "sqlite"
    except Exception:
        return False


@dataclass
class CacheEntry:
    payload: Any
    updated_at: datetime
    is_stale: bool
    age_seconds: int


def _estimate_payload_bytes(payload: Any) -> int:
    """Fast bounded heuristic estimate of in-memory RAM footprint for an L1 cache payload."""
    if payload is None:
        return 64
    if isinstance(payload, dict):
        pts = payload.get("points")
        if isinstance(pts, list):
            return 1024 + len(pts) * 320
        size = 240 + len(payload) * 96
        for idx, v in enumerate(payload.values()):
            if idx >= 16:
                break
            if isinstance(v, list):
                size += len(v) * 180
            elif isinstance(v, dict):
                size += len(v) * 96
            elif isinstance(v, str):
                size += len(v)
        return size
    if isinstance(payload, list):
        return 128 + len(payload) * 180
    if isinstance(payload, str):
        return 64 + len(payload)
    return 128


class CacheService:
    """Two-tier cache: memory-bounded L1 in-memory LRU + DB-backed multi-TTL JSON L2."""

    MAX_L1_ENTRIES = 128
    MAX_L1_BYTES = 12 * 1024 * 1024
    MAX_L1_ENTRY_BYTES = 2 * 1024 * 1024
    PURGE_INTERVAL_SECONDS = 3600
    STALE_GRACE_SECONDS = 14 * 86400
    QUOTE_CATEGORIES = {"quote", "fx"}
    LONG_LIVED_CATEGORIES = {"fundamentals", "segments", "surprises"}
    FUNDAMENTAL_CATEGORIES = {
        "fundamentals",
        "surprises",
        "segments",
        "peers",
        "peers_list",
        "prices",
        "overview",
    }

    def __init__(self) -> None:
        self._l1_lock = threading.RLock()
        self._l1: OrderedDict[tuple[int, str], tuple[Any, datetime, datetime, int]] = OrderedDict()
        self._l1_bytes = 0
        self._last_purge_mono = 0.0
        _active_cache_services.add(self)

    @staticmethod
    def _bind_id(db: Session) -> int:
        try:
            bind = db.get_bind()
            return id(getattr(bind, "engine", bind))
        except Exception:
            return 0

    def _put_l1(self, bind_id: int, key: str, payload: Any, updated_at: datetime, expires_at: datetime) -> None:
        comp_key = (bind_id, key)
        est_bytes = _estimate_payload_bytes(payload)
        with self._l1_lock:
            prev = self._l1.pop(comp_key, None)
            if prev is not None:
                self._l1_bytes = max(0, self._l1_bytes - prev[3])
            if est_bytes > self.MAX_L1_ENTRY_BYTES:
                return
            self._l1[comp_key] = (payload, updated_at, expires_at, est_bytes)
            self._l1_bytes += est_bytes
            self._l1.move_to_end(comp_key)
            while len(self._l1) > self.MAX_L1_ENTRIES or (
                self._l1_bytes > self.MAX_L1_BYTES and len(self._l1) > 1
            ):
                _, evicted = self._l1.popitem(last=False)
                self._l1_bytes = max(0, self._l1_bytes - evicted[3])

    def _evict_l1_key(self, bind_id: int, key: str) -> None:
        with self._l1_lock:
            prev = self._l1.pop((bind_id, key), None)
            if prev is not None:
                self._l1_bytes = max(0, self._l1_bytes - prev[3])

    def clear_memory(self, db: Optional[Session] = None, prefix: Optional[str] = None) -> int:
        bind_id = self._bind_id(db) if db is not None else None
        cleaned_prefix = prefix.strip() if prefix and prefix.strip() else None
        removed = 0
        with self._l1_lock:
            keys_to_drop = [
                k
                for k in list(self._l1.keys())
                if (bind_id is None or k[0] == bind_id)
                and (cleaned_prefix is None or k[1].startswith(cleaned_prefix))
            ]
            for k in keys_to_drop:
                prev = self._l1.pop(k, None)
                if prev is not None:
                    self._l1_bytes = max(0, self._l1_bytes - prev[3])
                removed += 1
        return removed

    def ttl_for_category(self, category: str) -> int:
        settings = get_settings()
        if category in self.QUOTE_CATEGORIES:
            return max(60, settings.CACHE_TTL_QUOTE_MINUTES * 60)
        if category in self.LONG_LIVED_CATEGORIES:
            return max(7 * 86400, settings.CACHE_TTL_FUNDAMENTALS_HOURS * 3600)
        return max(300, settings.CACHE_TTL_FUNDAMENTALS_HOURS * 3600)

    def get(self, db: Session, key: str, allow_stale: bool = False) -> Optional[CacheEntry]:
        now = utc_now()
        bind_id = self._bind_id(db)
        comp_key = (bind_id, key)

        with self._l1_lock:
            l1_hit = self._l1.get(comp_key)
            if l1_hit is not None:
                self._l1.move_to_end(comp_key)

        if l1_hit is not None:
            payload, updated_at, expires_at, _ = l1_hit
            is_stale = now >= expires_at
            if is_stale and not allow_stale:
                return None
            age_seconds = max(0, int((now - updated_at).total_seconds()))
            return CacheEntry(
                payload=payload,
                updated_at=updated_at,
                is_stale=is_stale,
                age_seconds=age_seconds,
            )

        row = db.get(MarketCache, key)
        if row is None:
            return None

        updated_at = ensure_utc(row.updated_at) or now
        expires_at = ensure_utc(row.expires_at) or now
        self._put_l1(bind_id, key, row.payload, updated_at, expires_at)

        is_stale = now >= expires_at
        if is_stale and not allow_stale:
            return None

        age_seconds = max(0, int((now - updated_at).total_seconds()))
        return CacheEntry(
            payload=row.payload,
            updated_at=updated_at,
            is_stale=is_stale,
            age_seconds=age_seconds,
        )

    def set(
        self,
        db: Session,
        key: str,
        category: str,
        payload: Any,
        ttl_seconds: Optional[int] = None,
    ) -> datetime:
        sanitized = sanitize_for_json(payload)
        now = utc_now()
        ttl = ttl_seconds if ttl_seconds is not None else self.ttl_for_category(category)
        expires_at = now + timedelta(seconds=max(1, ttl))

        if _is_sqlite_session(db):
            with _sqlite_write_lock:
                self._write_cache_row(db, key, category, sanitized, now, expires_at)
        else:
            self._write_cache_row(db, key, category, sanitized, now, expires_at)

        self._put_l1(self._bind_id(db), key, sanitized, now, expires_at)
        now_mono = time.monotonic()
        if now_mono - self._last_purge_mono >= self.PURGE_INTERVAL_SECONDS:
            self._last_purge_mono = now_mono
            try:
                self.purge_expired(db, grace_seconds=self.STALE_GRACE_SECONDS)
            except Exception:
                pass
        return now

    def purge_expired(self, db: Session, grace_seconds: int = STALE_GRACE_SECONDS) -> int:
        """Delete L2 cache rows expired beyond the stale-while-revalidate grace window."""
        cutoff = utc_now() - timedelta(seconds=max(0, int(grace_seconds)))
        if _is_sqlite_session(db):
            with _sqlite_write_lock:
                count = (
                    db.query(MarketCache)
                    .filter(MarketCache.expires_at < cutoff)
                    .delete(synchronize_session=False)
                )
                db.commit()
        else:
            count = (
                db.query(MarketCache)
                .filter(MarketCache.expires_at < cutoff)
                .delete(synchronize_session=False)
            )
            db.commit()

        deleted = int(count or 0)
        if deleted > 0:
            bind_id = self._bind_id(db)
            with self._l1_lock:
                expired_keys = [
                    k for k, v in list(self._l1.items()) if k[0] == bind_id and v[2] < cutoff
                ]
                for k in expired_keys:
                    prev = self._l1.pop(k, None)
                    if prev is not None:
                        self._l1_bytes = max(0, self._l1_bytes - prev[3])
        return deleted

    @staticmethod
    def _write_cache_row(
        db: Session,
        key: str,
        category: str,
        sanitized: Any,
        now: datetime,
        expires_at: datetime,
    ) -> None:
        row = db.get(MarketCache, key)
        if row is None:
            row = MarketCache(
                cache_key=key,
                category=category,
                payload=sanitized,
                updated_at=now,
                expires_at=expires_at,
            )
            db.add(row)
        else:
            row.category = category
            row.payload = sanitized
            row.updated_at = now
            row.expires_at = expires_at

        db.commit()

    def invalidate(self, db: Session, prefix: str) -> int:
        if _is_sqlite_session(db):
            with _sqlite_write_lock:
                count = (
                    db.query(MarketCache)
                    .filter(MarketCache.cache_key.startswith(prefix))
                    .delete(synchronize_session=False)
                )
                db.commit()
        else:
            count = (
                db.query(MarketCache)
                .filter(MarketCache.cache_key.startswith(prefix))
                .delete(synchronize_session=False)
            )
            db.commit()
        self.clear_memory(db, prefix)
        return int(count or 0)


@event.listens_for(MarketCache, "after_update")
@event.listens_for(MarketCache, "after_delete")
def _evict_l1_on_direct_orm_change(_mapper: Any, connection: Any, target: MarketCache) -> None:
    bind_id = id(getattr(connection, "engine", connection))
    key = getattr(target, "cache_key", None)
    if not key:
        return
    for svc in list(_active_cache_services):
        svc._evict_l1_key(bind_id, key)


cache_service = CacheService()

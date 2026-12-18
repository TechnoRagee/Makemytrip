"""
Shared synchronous Redis sliding-window helper with graceful in-memory fallback.
Used by AuthService (login lockout) and PasswordResetService (reset throttling)
so counters are shared across Uvicorn/Gunicorn worker processes when Redis is enabled.
"""

from __future__ import annotations

import threading
import uuid
from typing import List, Optional

from flight_aggregator.core.config import settings

_client_lock = threading.Lock()
_sync_redis = None


def _get_sync_redis():
    global _sync_redis
    if (settings.CACHE_BACKEND or "").strip().lower() == "memory":
        return None
    if _sync_redis is not None:
        return _sync_redis
    with _client_lock:
        if _sync_redis is None:
            try:
                import redis
                _sync_redis = redis.from_url(
                    settings.REDIS_URL,
                    socket_connect_timeout=0.5,
                    socket_timeout=0.5,
                    decode_responses=True,
                )
            except Exception:
                return None
    return _sync_redis


def redis_window_hits(key: str, cutoff: float) -> Optional[List[float]]:
    """Return sorted timestamps > cutoff from a Redis ZSET, or None if Redis is unavailable."""
    client = _get_sync_redis()
    if client is None:
        return None
    try:
        pipe = client.pipeline()
        pipe.zremrangebyscore(key, "-inf", cutoff)
        pipe.zrange(key, 0, -1, withscores=True)
        _, items = pipe.execute()
        return [float(score) for _, score in items]
    except Exception:
        return None


def redis_window_add(key: str, now: float, window_seconds: int) -> bool:
    """Record an event timestamp in a Redis ZSET with TTL. Returns True if persisted in Redis."""
    client = _get_sync_redis()
    if client is None:
        return False
    try:
        member = f"{now}:{uuid.uuid4().hex[:8]}"
        pipe = client.pipeline()
        pipe.zadd(key, {member: now})
        pipe.expire(key, max(1, int(window_seconds) + 60))
        pipe.execute()
        return True
    except Exception:
        return False


def redis_window_clear(key: str) -> None:
    """Delete a Redis sliding-window key if Redis is available."""
    client = _get_sync_redis()
    if client is None:
        return
    try:
        client.delete(key)
    except Exception:
        pass


def redis_window_clear_prefix(prefix: str) -> None:
    """Delete all Redis keys matching a prefix (used in test resets)."""
    client = _get_sync_redis()
    if client is None:
        return
    try:
        keys = list(client.scan_iter(match=f"{prefix}*", count=200))
        if keys:
            client.delete(*keys)
    except Exception:
        pass

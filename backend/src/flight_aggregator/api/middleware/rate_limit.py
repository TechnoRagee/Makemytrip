"""
Configurable sliding-window rate limiting middleware with Redis support and bounded LRU memory fallback.
Respects settings.RATE_LIMIT_ENABLED and settings.RATE_LIMIT_PER_MINUTE.
"""

from collections import OrderedDict
import hashlib
import hmac
import threading
import time
from typing import List, Optional, Tuple
import uuid
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from flight_aggregator.cache import get_cache
from flight_aggregator.cache.redis_cache import RedisCache
from flight_aggregator.core.config import settings
from flight_aggregator.core.logging import logger
from flight_aggregator.core.security import resolve_client_ip

_EXEMPT_EXACT_PATHS = frozenset({
    "/health",
    "/api/v1/health",
    "/metrics",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/favicon.ico",
    "/admin",
    "/admin/",
    "/admin.html",
    "/admin/login",
    "/admin/login.html",
    "/admin-login.html",
    "/admin/reset-password",
    "/admin/dashboard",
})

_EXEMPT_PREFIXES = (
    "/assets/",
    "/css/",
    "/js/",
    "/railway-timetable/img/",
)

_STATIC_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".css",
    ".js",
    ".woff",
    ".woff2",
    ".ttf",
    ".map",
)

_MAX_MEMORY_BUCKETS = 10000


def _is_rate_limit_exempt(path: str) -> bool:
    """Return True for health/docs, admin HTML shell, and static asset routes."""
    low = path.lower()
    if low in _EXEMPT_EXACT_PATHS:
        return True
    if low.startswith(_EXEMPT_PREFIXES) or low.endswith(_STATIC_EXTENSIONS):
        return True
    return False


def _validate_api_key(raw_key: Optional[str]) -> Optional[str]:
    """Validate X-API-Key against configured keys in constant time; return safe hashed ID or None."""
    if not raw_key:
        return None
    candidate = raw_key.strip()
    if not candidate or len(candidate) > 256:
        return None
    for valid in settings.valid_api_keys:
        if hmac.compare_digest(candidate, valid):
            digest = hashlib.sha256(candidate.encode("utf-8")).hexdigest()[:16]
            return f"key:{digest}"
    return None


def _resolve_route_policy(path: str, method: str, base_limit: int) -> Tuple[str, int]:
    """
    Return (bucket_suffix, per_minute_limit) scoped by endpoint sensitivity.
    Prevents brute-force on login/token minting and abuse on heavy upload/export endpoints.
    """
    low = path.lower()
    upper_method = (method or "GET").upper()

    if low in ("/api/v1/admin/auth/forgot-password", "/api/v1/admin/auth/reset-password"):
        return ":password_reset", min(base_limit, 10)
    if low == "/api/v1/admin/auth/login":
        return ":login", min(base_limit, 20)
    if low == "/api/v1/public-token":
        return ":public_token", min(base_limit, 30)
    if low.startswith((
        "/api/v1/admin/upload/",
        "/api/v1/admin/export/",
        "/api/v1/admin/auth/users",
        "/api/v1/admin/auth/change-password",
        "/api/v1/admin/refresh-fares",
        "/api/v1/flight-schedule/sync-live",
    )):
        return ":admin_sensitive", min(base_limit, 30)
    if low.startswith("/api/v1/admin/") and upper_method in ("POST", "PUT", "PATCH", "DELETE"):
        return ":admin_write", max(base_limit, 60)
    if low.startswith("/api/v1/admin/"):
        return ":admin_read", max(base_limit * 2, 120)
    return "", base_limit


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        # Bounded LRU OrderedDict: bucket_key -> list[epoch_timestamp]
        self._history: OrderedDict[str, List[float]] = OrderedDict()
        self._lock = threading.Lock()

    async def _check_redis_limit(
        self, bucket_key: str, now: float, window_start: float, limit: int
    ) -> Optional[Tuple[int, float]]:
        """Check sliding window via Redis sorted set when RedisCache is active; returns (count, oldest_ts) or None."""
        cache = await get_cache()
        if not isinstance(cache, RedisCache):
            return None
        try:
            client = await cache._get_client()
            redis_key = f"rl:{bucket_key}"
            member = f"{now:.6f}:{uuid.uuid4().hex[:8]}"
            pipe = client.pipeline(transaction=True)
            pipe.zremrangebyscore(redis_key, 0, window_start)
            pipe.zcard(redis_key)
            pipe.zrange(redis_key, 0, 0, withscores=True)
            _, count, oldest = await pipe.execute()
            count_int = int(count or 0)
            if count_int >= limit:
                oldest_ts = float(oldest[0][1]) if oldest else now
                return count_int, oldest_ts
            pipe2 = client.pipeline(transaction=True)
            pipe2.zadd(redis_key, {member: now})
            pipe2.expire(redis_key, 65)
            await pipe2.execute()
            return count_int, now
        except Exception as redis_err:
            cache.note_failure(redis_err, "rate-limit check (using bounded memory instead)")
            return None

    def _check_memory_limit(
        self, bucket_key: str, now: float, window_start: float, limit: int
    ) -> Tuple[bool, int, float]:
        """Thread-safe, bounded LRU sliding-window check in memory."""
        with self._lock:
            existing = self._history.get(bucket_key)
            timestamps = [t for t in existing if t > window_start] if existing else []

            if limit <= 0 or len(timestamps) >= limit:
                if existing is not None:
                    self._history[bucket_key] = timestamps
                    self._history.move_to_end(bucket_key)
                return True, len(timestamps), (timestamps[0] if timestamps else now)

            timestamps.append(now)
            self._history[bucket_key] = timestamps
            self._history.move_to_end(bucket_key)

            # Prune stale/oldest buckets to strictly bound memory usage
            if len(self._history) > _MAX_MEMORY_BUCKETS:
                stale_keys = [
                    k for k, v in list(self._history.items())
                    if not v or v[-1] <= window_start
                ]
                for k in stale_keys:
                    self._history.pop(k, None)
                while len(self._history) > _MAX_MEMORY_BUCKETS:
                    self._history.popitem(last=False)

            return False, len(timestamps), timestamps[0]

    async def dispatch(self, request: Request, call_next):
        if not settings.RATE_LIMIT_ENABLED:
            return await call_next(request)

        if _is_rate_limit_exempt(request.url.path):
            return await call_next(request)

        client_ip = resolve_client_ip(request)
        valid_key_id = _validate_api_key(request.headers.get("X-API-Key"))
        # Only verified API keys receive a separate key bucket; invalid/arbitrary headers fall back to IP
        client_id = valid_key_id if valid_key_id else f"ip:{client_ip}"

        bucket_suffix, limit = _resolve_route_policy(
            request.url.path, request.method, settings.RATE_LIMIT_PER_MINUTE
        )
        bucket_key = f"{client_id}{bucket_suffix}"

        now = time.time()
        window_start = now - 60.0  # 1-minute window

        exceeded = False
        current_count = 0
        oldest_ts = now

        redis_result = await self._check_redis_limit(bucket_key, now, window_start, limit)
        if redis_result is not None:
            current_count, oldest_ts = redis_result
            if current_count >= limit:
                exceeded = True
            else:
                current_count += 1
        else:
            exceeded, current_count, oldest_ts = self._check_memory_limit(
                bucket_key, now, window_start, limit
            )

        if exceeded:
            logger.warning(f"Rate limit exceeded for {bucket_key} ({current_count}/{limit})")
            try:
                from flight_aggregator.services.audit_service import AuditService
                await run_in_threadpool(
                    AuditService.log_event,
                    action="RATE_LIMIT_EXCEEDED",
                    module="RATE_LIMITER",
                    event_category="SECURITY",
                    outcome="BLOCKED",
                    severity="MEDIUM",
                    resource_type="HTTP_ENDPOINT",
                    resource_id=request.url.path,
                    source_ip=client_ip,
                    user_agent=request.headers.get("User-Agent", ""),
                    metadata={"limit": limit, "hits": current_count, "method": request.method, "bucket": bucket_key},
                    failure_reason=f"Rate limit {current_count}/{limit} exceeded",
                )
            except Exception as audit_err:
                logger.warning(f"Failed to write rate-limit audit event: {audit_err}")
            retry_after = max(1, int(60 - (now - oldest_ts)))
            return JSONResponse(
                status_code=429,
                content={
                    "error": "Too Many Requests",
                    "detail": f"Rate limit of {limit} requests per minute exceeded. Please slow down.",
                    "retry_after_seconds": retry_after,
                },
                headers={"Retry-After": str(retry_after), "Cache-Control": "no-store"},
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(max(0, limit - current_count))
        return response

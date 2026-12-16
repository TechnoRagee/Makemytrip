"""
Unified Cache factory and singleton provider.
"""

import asyncio
import hashlib
import json
from typing import Any, Callable, List, Optional

from starlette.concurrency import run_in_threadpool

from flight_aggregator.core.config import settings
from flight_aggregator.core.logging import logger
from flight_aggregator.cache.base import BaseCache
from flight_aggregator.cache.loader import Loader, load_through
from flight_aggregator.cache.memory_cache import MemoryCache
from flight_aggregator.cache.pending import pending_clears
from flight_aggregator.cache.redis_cache import RETRY_AFTER_SECONDS, RedisCache

_cache_instance: Optional[BaseCache] = None


async def get_cache() -> BaseCache:
    """
    Returns configured cache instance.
    If 'auto', attempts to connect to Redis; falls back to MemoryCache seamlessly if Redis is unreachable.
    """
    global _cache_instance
    if _cache_instance is not None:
        return _cache_instance

    if settings.CACHE_BACKEND == "memory":
        logger.info("Using in-memory cache backend.")
        _cache_instance = MemoryCache()
        return _cache_instance

    if settings.CACHE_BACKEND in ("redis", "auto"):
        redis_cache = RedisCache(settings.REDIS_URL)
        # Test connection
        is_healthy = await redis_cache.health_check()
        if is_healthy:
            logger.info("Connected successfully to Redis cache backend.")
            _cache_instance = redis_cache
            return _cache_instance
        elif settings.CACHE_BACKEND == "redis":
            logger.warning("Redis backend requested but unreachable. Using MemoryCache fallback.")
        else:
            logger.info("Redis not reachable locally. Automatically fell back to high-performance MemoryCache.")

    _cache_instance = MemoryCache()
    return _cache_instance


async def invalidate(patterns: List[str]) -> None:
    """
    Clear cached data after a change. If Redis cannot be reached, the clear is kept on disk and repeated
    when it can, also when this process has been using the in-memory cache since it started without Redis.
    """
    cache = await get_cache()
    if settings.CACHE_BACKEND != "memory" and not isinstance(cache, RedisCache):
        await asyncio.to_thread(pending_clears.add, list(patterns))
    for pattern in patterns:
        await cache.delete_pattern(pattern)


async def retry_pending_clears() -> None:
    """Background task: carry out postponed clears soon after Redis returns, without waiting for a visitor."""
    if settings.CACHE_BACKEND == "memory":
        return
    own_redis: Optional[RedisCache] = None
    while True:
        try:
            if pending_clears.any():
                cache = await get_cache()
                if not isinstance(cache, RedisCache):
                    cache = own_redis = own_redis or RedisCache(settings.REDIS_URL)
                await cache.clear_pending()
        except Exception as exc:
            logger.warning(f"Postponed cache clears are still waiting for Redis: {exc}")
        await asyncio.sleep(RETRY_AFTER_SECONDS)


async def get_or_load(key: str, ttl_seconds: int, loader: Loader) -> Any:
    """
    Return the cached value for `key`, or run `loader` once, cache its result and return it.

    Concurrent callers of the same key share one loader run, so treat the result as read-only.
    `loader` takes no arguments and is awaited, e.g. lambda: run_in_threadpool(query, arg).
    It must not use request-scoped resources (a DB session), because it can outlive the request.
    A None result and exceptions are passed on but not cached.
    """
    return await load_through(await get_cache(), key, ttl_seconds, loader)


def make_key(prefix: str, *args: Any, **kwargs: Any) -> str:
    """Unambiguous key for a call: JSON keeps arguments that contain separators apart."""
    if not args and not kwargs:
        return prefix
    params = json.dumps([args, kwargs], sort_keys=True, separators=(",", ":"))
    if len(params) > 200:
        params = hashlib.sha256(params.encode()).hexdigest()
    return f"{prefix}:{params}"


async def cached_query(prefix: str, ttl_seconds: int, func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Run a blocking query function in the thread pool through get_or_load, keyed by its arguments."""
    key = make_key(prefix, *args, **kwargs)
    return await get_or_load(key, ttl_seconds, lambda: run_in_threadpool(func, *args, **kwargs))


__all__ = ["BaseCache", "MemoryCache", "RedisCache", "cached_query", "get_cache", "get_or_load", "invalidate", "make_key", "retry_pending_clears"]

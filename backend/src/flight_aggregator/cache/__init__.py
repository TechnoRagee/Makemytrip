"""
Unified Cache factory and singleton provider.
"""

from typing import Any, Optional
from flight_aggregator.core.config import settings
from flight_aggregator.core.logging import logger
from flight_aggregator.cache.base import BaseCache
from flight_aggregator.cache.loader import Loader, load_through
from flight_aggregator.cache.memory_cache import MemoryCache
from flight_aggregator.cache.redis_cache import RedisCache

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


async def get_or_load(key: str, ttl_seconds: int, loader: Loader) -> Any:
    """
    Return the cached value for `key`, or run `loader` once, cache its result and return it.

    Concurrent callers of the same key share one loader run, so treat the result as read-only.
    `loader` takes no arguments and is awaited, e.g. lambda: run_in_threadpool(query, arg).
    It must not use request-scoped resources (a DB session), because it can outlive the request.
    A None result and exceptions are passed on but not cached.
    """
    return await load_through(await get_cache(), key, ttl_seconds, loader)


__all__ = ["BaseCache", "MemoryCache", "RedisCache", "get_cache", "get_or_load"]

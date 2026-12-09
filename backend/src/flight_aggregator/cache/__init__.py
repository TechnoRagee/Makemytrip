"""
Unified Cache factory and singleton provider.
"""

from typing import Optional
from flight_aggregator.core.config import settings
from flight_aggregator.core.logging import logger
from flight_aggregator.cache.base import BaseCache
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


__all__ = ["BaseCache", "MemoryCache", "RedisCache", "get_cache"]

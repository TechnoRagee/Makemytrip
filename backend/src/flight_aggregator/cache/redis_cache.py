"""
Redis cache implementation using redis.asyncio.
"""

import asyncio
import weakref
from typing import Any, Optional
from flight_aggregator.cache import serialization
from flight_aggregator.cache.base import BaseCache
from flight_aggregator.cache.sections import CACHE_SECTIONS
from flight_aggregator.core.logging import logger

try:
    import redis.asyncio as aioredis
    HAS_REDIS = True
except ImportError:
    HAS_REDIS = False

# Counter shared by all processes, increased by every invalidation (see BaseCache.generation)
GENERATION_KEY = "cache:generation"

# Compare and store in one step, so an invalidation cannot slip in between
_SET_IF_GENERATION = """
if (redis.call('GET', KEYS[1]) or '0') ~= ARGV[1] then return 0 end
redis.call('SETEX', KEYS[2], ARGV[2], ARGV[3])
return 1
"""


class RedisCache(BaseCache):
    def __init__(self, redis_url: str):
        self.redis_url = redis_url
        # One client (and connection pool) per running event loop. redis.asyncio
        # connections are bound to the loop that created them; sharing one pool
        # across loops (uvicorn + Celery asyncio.run, TestClient portals, etc.)
        # causes "attached to a different loop" errors and can hang loop shutdown.
        # Weak keys let a client be dropped once its loop is garbage-collected.
        self._clients: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Any]" = weakref.WeakKeyDictionary()

    async def _get_client(self):
        if not HAS_REDIS:
            raise RuntimeError("redis package is not installed.")
        loop = asyncio.get_running_loop()
        client = self._clients.get(loop)
        if client is None:
            client = aioredis.from_url(
                self.redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=2.0,
            )
            self._clients[loop] = client
        return client

    async def get(self, key: str) -> Optional[Any]:
        try:
            client = await self._get_client()
            val = await client.get(key)
            if val is None:
                return None
            try:
                return serialization.loads(val)
            except Exception:
                return val
        except Exception as e:
            logger.warning(f"Redis get failed for key {key}: {e}")
            return None

    async def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> None:
        try:
            client = await self._get_client()
            # Always JSON-encode so get()'s JSON decoding round-trips types exactly
            # (a raw "123" string would otherwise come back as int 123).
            serialized = serialization.dumps(value)
            if ttl_seconds:
                await client.setex(key, ttl_seconds, serialized)
            else:
                await client.set(key, serialized)
        except Exception as e:
            logger.warning(f"Redis set failed for key {key}: {e}")

    async def generation(self) -> Optional[str]:
        try:
            client = await self._get_client()
            return await client.get(GENERATION_KEY) or "0"
        except Exception as e:
            logger.warning(f"Redis generation lookup failed: {e}")
            return None

    async def set_if_generation(self, key: str, value: Any, ttl_seconds: int, generation: str) -> bool:
        try:
            client = await self._get_client()
            stored = await client.eval(
                _SET_IF_GENERATION, 2, GENERATION_KEY, key, generation, ttl_seconds, serialization.dumps(value)
            )
            return bool(stored)
        except Exception as e:
            logger.warning(f"Redis set failed for key {key}: {e}")
            return False

    async def delete(self, key: str) -> None:
        try:
            client = await self._get_client()
            await client.incr(GENERATION_KEY)
            await client.delete(key)
        except Exception as e:
            logger.warning(f"Redis delete failed for key {key}: {e}")

    async def delete_pattern_or_raise(self, pattern: str) -> int:
        """Like delete_pattern, but a Redis error is raised instead of logged."""
        client = await self._get_client()
        await client.incr(GENERATION_KEY)  # before the scan: loads already running will not be stored
        deleted = 0
        batch = []
        async for key in client.scan_iter(match=pattern, count=200):
            batch.append(key)
            if len(batch) >= 200:
                deleted += int(await client.delete(*batch))
                batch.clear()
        if batch:
            deleted += int(await client.delete(*batch))
        return deleted

    async def delete_pattern(self, pattern: str) -> int:
        try:
            return await self.delete_pattern_or_raise(pattern)
        except Exception as e:
            logger.warning(f"Redis delete_pattern failed for pattern {pattern}: {e}")
            return 0

    async def exists(self, key: str) -> bool:
        try:
            client = await self._get_client()
            res = await client.exists(key)
            return bool(res)
        except Exception:
            return False

    async def clear(self) -> None:
        # Clear application namespaces via SCAN+DEL rather than global FLUSHDB
        for patterns in CACHE_SECTIONS.values():
            for pattern in patterns:
                await self.delete_pattern(pattern)

    async def health_check(self) -> bool:
        try:
            client = await self._get_client()
            res = await client.ping()
            return bool(res)
        except Exception:
            return False

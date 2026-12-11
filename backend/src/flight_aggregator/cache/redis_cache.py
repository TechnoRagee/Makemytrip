"""
Redis cache implementation using redis.asyncio.
"""

import json
from typing import Any, Optional
from flight_aggregator.cache.base import BaseCache
from flight_aggregator.core.logging import logger

try:
    import redis.asyncio as aioredis
    HAS_REDIS = True
except ImportError:
    HAS_REDIS = False


class RedisCache(BaseCache):
    def __init__(self, redis_url: str):
        self.redis_url = redis_url
        self._client: Optional[any] = None

    async def _get_client(self):
        if not HAS_REDIS:
            raise RuntimeError("redis package is not installed.")
        if self._client is None:
            self._client = aioredis.from_url(
                self.redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=2.0,
            )
        return self._client

    async def get(self, key: str) -> Optional[Any]:
        try:
            client = await self._get_client()
            val = await client.get(key)
            if val is None:
                return None
            try:
                return json.loads(val)
            except Exception:
                return val
        except Exception as e:
            logger.warning(f"Redis get failed for key {key}: {e}")
            return None

    async def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> None:
        try:
            client = await self._get_client()
            # Always JSON-encode so get()'s json.loads round-trips types exactly
            # (a raw "123" string would otherwise come back as int 123).
            serialized = json.dumps(value)
            if ttl_seconds:
                await client.setex(key, ttl_seconds, serialized)
            else:
                await client.set(key, serialized)
        except Exception as e:
            logger.warning(f"Redis set failed for key {key}: {e}")

    async def delete(self, key: str) -> None:
        try:
            client = await self._get_client()
            await client.delete(key)
        except Exception as e:
            logger.warning(f"Redis delete failed for key {key}: {e}")

    async def delete_pattern(self, pattern: str) -> int:
        try:
            client = await self._get_client()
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
        for prefix in ("hotels:*", "flights:*", "trains:*", "buses:*", "trips:*", "fares:*", "status:*"):
            await self.delete_pattern(prefix)

    async def health_check(self) -> bool:
        try:
            client = await self._get_client()
            res = await client.ping()
            return bool(res)
        except Exception:
            return False

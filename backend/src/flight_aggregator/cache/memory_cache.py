"""
Thread-safe and async in-memory cache with TTL expiration.
Serves as local fallback when Redis is unavailable.
"""

import asyncio
import fnmatch
import time
from typing import Any, Dict, Optional, Tuple
from flight_aggregator.cache.base import BaseCache


class MemoryCache(BaseCache):
    def __init__(self):
        # Maps key -> (value, expire_timestamp_epoch or None)
        self._store: Dict[str, Tuple[Any, Optional[float]]] = {}
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> Optional[Any]:
        async with self._lock:
            entry = self._store.get(key)
            if not entry:
                return None
            val, expire_at = entry
            if expire_at and time.time() > expire_at:
                del self._store[key]
                return None
            return val

    async def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> None:
        async with self._lock:
            expire_at = (time.time() + ttl_seconds) if ttl_seconds else None
            self._store[key] = (value, expire_at)

    async def delete(self, key: str) -> None:
        async with self._lock:
            self._store.pop(key, None)

    async def delete_pattern(self, pattern: str) -> int:
        async with self._lock:
            matched = [k for k in self._store.keys() if fnmatch.fnmatchcase(k, pattern)]
            for k in matched:
                del self._store[k]
            return len(matched)

    async def exists(self, key: str) -> bool:
        return (await self.get(key)) is not None

    async def clear(self) -> None:
        async with self._lock:
            self._store.clear()

    async def health_check(self) -> bool:
        return True

"""
Async in-memory cache with TTL expiration and a size limit.
Serves as local fallback when Redis is unavailable.

Values are stored as JSON text, as in Redis. That gives an exact size for the limit, the same types
back from either backend, and a private copy for each caller.
"""

import asyncio
import fnmatch
import time
from collections import OrderedDict
from typing import Any, Optional, Tuple

from flight_aggregator.cache import serialization
from flight_aggregator.cache.base import BaseCache
from flight_aggregator.core.config import settings
from flight_aggregator.core.logging import logger

# Approximate bookkeeping cost of one entry (dict slot, tuple, string headers)
_ENTRY_OVERHEAD_BYTES = 300


class MemoryCache(BaseCache):
    def __init__(self, max_bytes: Optional[int] = None):
        self.max_bytes = settings.CACHE_MEMORY_MAX_MB * 1024 * 1024 if max_bytes is None else max_bytes
        # Maps key -> (json text, expire_timestamp_epoch or None), least recently used first
        self._store: "OrderedDict[str, Tuple[str, Optional[float]]]" = OrderedDict()
        self._bytes = 0
        self._generation = 0
        self._lock = asyncio.Lock()

    @staticmethod
    def _size(key: str, text: str) -> int:
        return len(key.encode("utf-8", "surrogatepass")) + len(text) + _ENTRY_OVERHEAD_BYTES  # JSON text is ASCII

    def _remove(self, key: str) -> None:
        entry = self._store.pop(key, None)
        if entry is not None:
            self._bytes -= self._size(key, entry[0])

    def _encode(self, key: str, value: Any) -> Optional[str]:
        try:
            return serialization.dumps(value)
        except (TypeError, ValueError) as e:
            logger.warning(f"Memory cache set failed for key {key}: {e}")
            return None

    def _put(self, key: str, text: str, ttl_seconds: Optional[int]) -> None:
        self._remove(key)
        size = self._size(key, text)
        if size > self.max_bytes:
            logger.warning(f"Value for cache key {key} ({size} bytes) exceeds CACHE_MEMORY_MAX_MB; not cached.")
            return
        while self._bytes + size > self.max_bytes:
            self._remove(next(iter(self._store)))
        expire_at = (time.time() + ttl_seconds) if ttl_seconds else None
        self._store[key] = (text, expire_at)
        self._bytes += size

    async def get(self, key: str) -> Optional[Any]:
        async with self._lock:
            entry = self._store.get(key)
            if not entry:
                return None
            text, expire_at = entry
            if expire_at and time.time() > expire_at:
                self._remove(key)
                return None
            self._store.move_to_end(key)
        return serialization.loads(text)

    async def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> None:
        text = self._encode(key, value)
        if text is None:
            return
        async with self._lock:
            self._put(key, text, ttl_seconds)

    async def generation(self) -> Optional[str]:
        return str(self._generation)

    async def set_if_generation(self, key: str, value: Any, ttl_seconds: int, generation: str) -> bool:
        text = self._encode(key, value)
        if text is None:
            return False
        async with self._lock:
            if generation != str(self._generation):
                return False
            self._put(key, text, ttl_seconds)
            return True

    async def delete(self, key: str) -> None:
        async with self._lock:
            self._generation += 1
            self._remove(key)

    async def delete_pattern(self, pattern: str) -> int:
        async with self._lock:
            self._generation += 1
            matched = [k for k in self._store.keys() if fnmatch.fnmatchcase(k, pattern)]
            for k in matched:
                self._remove(k)
            return len(matched)

    async def exists(self, key: str) -> bool:
        return (await self.get(key)) is not None

    async def clear(self) -> None:
        async with self._lock:
            self._generation += 1
            self._store.clear()
            self._bytes = 0

    async def health_check(self) -> bool:
        return True

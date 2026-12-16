"""
Redis cache implementation using redis.asyncio.
"""

import asyncio
import re
import time
import weakref
from typing import Any, List, Optional
from flight_aggregator.cache import serialization
from flight_aggregator.cache.base import BaseCache
from flight_aggregator.cache.pending import pending_clears
from flight_aggregator.cache.sections import CACHE_SECTIONS
from flight_aggregator.core.logging import logger

try:
    import redis.asyncio as aioredis
    from redis.exceptions import ConnectionError as RedisConnectionError, TimeoutError as RedisTimeoutError
    HAS_REDIS = True
except ImportError:
    HAS_REDIS = False
    RedisConnectionError = RedisTimeoutError = ConnectionError

# Counter shared by all processes, increased by every invalidation (see BaseCache.generation)
GENERATION_KEY = "cache:generation"

# Compare and store in one step, so an invalidation cannot slip in between
_SET_IF_GENERATION = """
if (redis.call('GET', KEYS[1]) or '0') ~= ARGV[1] then return 0 end
redis.call('SETEX', KEYS[2], ARGV[2], ARGV[3])
return 1
"""


# After a connection failure Redis is skipped for this long, so an outage costs one slow request
# now and then instead of several timeouts on every page.
RETRY_AFTER_SECONDS = 10.0


class RedisPausedError(Exception):
    """Redis failed moments ago and is not being contacted yet."""


class RedisCache(BaseCache):
    def __init__(self, redis_url: str):
        self.redis_url = redis_url
        # One client (and connection pool) per running event loop. redis.asyncio
        # connections are bound to the loop that created them; sharing one pool
        # across loops (uvicorn + Celery asyncio.run, TestClient portals, etc.)
        # causes "attached to a different loop" errors and can hang loop shutdown.
        # Weak keys let a client be dropped once its loop is garbage-collected.
        self._clients: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Any]" = weakref.WeakKeyDictionary()
        self._paused_until = 0.0
        self._pending_locks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = weakref.WeakKeyDictionary()

    def note_failure(self, exc: Exception, action: str) -> None:
        """Log a failed operation; a connection problem also pauses further use of Redis."""
        if isinstance(exc, RedisPausedError):
            return
        logger.warning(f"Redis {action} failed: {exc}")
        if isinstance(exc, (RedisConnectionError, RedisTimeoutError, OSError, asyncio.TimeoutError)):
            self._paused_until = time.monotonic() + RETRY_AFTER_SECONDS

    async def _get_client(self, even_if_paused: bool = False):
        if not even_if_paused and time.monotonic() < self._paused_until:
            raise RedisPausedError("Redis is paused after a connection failure")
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
                socket_timeout=5.0,
            )
            self._clients[loop] = client
        return client

    async def get(self, key: str) -> Optional[Any]:
        try:
            client = await self._get_client()
            if pending_clears.being_changed(key):
                return None  # an edit is running: the stored value may already be out of date
            if pending_clears.any():
                # Redis is back, or a process died: what Redis still holds may be out of date
                await self.clear_pending()
            val = await client.get(key)
            if val is None:
                return None
            try:
                return serialization.loads(val)
            except Exception:
                return val
        except Exception as e:
            self.note_failure(e, f"get for key {key}")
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
            self.note_failure(e, f"set for key {key}")

    async def generation(self) -> Optional[str]:
        try:
            client = await self._get_client()
            return await client.get(GENERATION_KEY) or "0"
        except Exception as e:
            self.note_failure(e, "generation lookup")
            return None

    async def set_if_generation(self, key: str, value: Any, ttl_seconds: int, generation: str) -> bool:
        try:
            client = await self._get_client()
            stored = await client.eval(
                _SET_IF_GENERATION, 2, GENERATION_KEY, key, generation, ttl_seconds, serialization.dumps(value)
            )
            return bool(stored)
        except Exception as e:
            self.note_failure(e, f"set for key {key}")
            return False

    async def delete(self, key: str) -> None:
        await self.delete_pattern(re.sub(r"([*?\[\]\\])", r"\\\1", key))

    async def delete_pattern_or_raise(self, pattern: str) -> int:
        """Like delete_pattern, but a Redis error is raised instead of logged."""
        client = await self._get_client(even_if_paused=True)  # never skip an invalidation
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
        """Clear now, or as soon as Redis can be reached again, also after a restart."""
        return await self.carry_out(await asyncio.to_thread(pending_clears.add, [pattern]), [pattern])

    async def carry_out(self, token: str, patterns: List[str]) -> int:
        """Do a recorded clear. If Redis fails, it stays recorded and is retried."""
        deleted = 0
        try:
            for pattern in patterns:
                deleted += await self.delete_pattern_or_raise(pattern)
        except Exception as e:
            self.note_failure(e, f"cache clear for {', '.join(patterns)} (will be retried)")
            return deleted
        await asyncio.to_thread(pending_clears.done, [token])
        return deleted

    async def clear_pending(self) -> int:
        """Carry out the recorded clears. Raises if Redis still fails; they then stay recorded."""
        lock = self._pending_locks.setdefault(asyncio.get_running_loop(), asyncio.Lock())
        async with lock:
            waiting = await asyncio.to_thread(pending_clears.read)
            deleted = 0
            for pattern in dict.fromkeys(p for patterns in waiting.values() for p in patterns):
                deleted += await self.delete_pattern_or_raise(pattern)
            if waiting:
                await asyncio.to_thread(pending_clears.done, list(waiting))
                logger.info(f"Carried out {len(waiting)} postponed cache clears ({deleted} entries removed).")
            return deleted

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
            client = await self._get_client(even_if_paused=True)
            res = await client.ping()
            self._paused_until = 0.0
            return bool(res)
        except Exception:
            return False

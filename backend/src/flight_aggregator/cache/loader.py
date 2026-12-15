"""
Get-or-load with single flight: concurrent requests for the same missing key share one load.

The sharing is per server process. Several processes may each run one load for the same key.
"""

import asyncio
import weakref
from typing import Any, Awaitable, Callable, Dict, Tuple

from flight_aggregator.cache import serialization
from flight_aggregator.cache.base import BaseCache
from flight_aggregator.core.logging import logger

Loader = Callable[[], Awaitable[Any]]

# Tasks belong to the event loop that created them (tests and workers run several loops).
_inflight: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Dict[Tuple[int, str], asyncio.Task]]" = (
    weakref.WeakKeyDictionary()
)


async def _get_or_load(cache: BaseCache, key: str, ttl_seconds: int, loader: Loader) -> Any:
    cached = await cache.get(key)
    if cached is not None:
        return cached

    # Read before loading: if the cache is cleared while the query runs, the result may already be
    # out of date and must not be stored.
    generation = await cache.generation()
    value = await loader()
    if value is None:
        return None
    try:
        # Same plain JSON types on a miss as on a hit.
        value = serialization.loads(serialization.dumps(value))
    except (TypeError, ValueError) as exc:
        logger.warning(f"Result for cache key {key} cannot be cached: {exc}")
        return value
    if generation is not None:
        await cache.set_if_generation(key, value, ttl_seconds, generation)
    return value


async def load_through(cache: BaseCache, key: str, ttl_seconds: int, loader: Loader) -> Any:
    tasks = _inflight.setdefault(asyncio.get_running_loop(), {})
    flight_key = (id(cache), key)
    task = tasks.get(flight_key)
    if task is None:
        task = asyncio.create_task(_get_or_load(cache, key, ttl_seconds, loader))
        tasks[flight_key] = task

        def _finished(done: asyncio.Task) -> None:
            tasks.pop(flight_key, None)
            if not done.cancelled():
                done.exception()  # mark as retrieved even if every waiter has gone away

        task.add_done_callback(_finished)
    # shield: one client disconnecting must not cancel the load the others are waiting for
    return await asyncio.shield(task)

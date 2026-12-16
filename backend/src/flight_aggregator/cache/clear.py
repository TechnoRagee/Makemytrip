"""Clear cached sections from outside the server process (command line, import scripts)."""

import asyncio
import sys
from contextlib import contextmanager
from typing import Iterator, List

from flight_aggregator.cache.pending import pending_clears
from flight_aggregator.cache.redis_cache import RedisCache
from flight_aggregator.cache.sections import CACHE_SECTIONS
from flight_aggregator.core.config import settings


def _postpone(sections: List[str]) -> None:
    pending_clears.add([pattern for section in sections for pattern in CACHE_SECTIONS[section]])
    print("The request is saved: a server on this machine clears these sections when Redis is back.", file=sys.stderr)


async def _clear(sections: List[str]) -> int:
    cache = RedisCache(settings.REDIS_URL)
    if settings.CACHE_BACKEND == "memory" or not await cache.health_check():
        reason = "CACHE_BACKEND=memory" if settings.CACHE_BACKEND == "memory" else "Redis is not reachable"
        print(
            f"Nothing cleared: {reason}. A server using the in-memory cache keeps it inside its own "
            "process; restart the server to clear it.",
            file=sys.stderr,
        )
        if settings.CACHE_BACKEND != "memory":
            _postpone(sections)
        return 1
    try:
        for section in sections:
            count = 0
            for pattern in CACHE_SECTIONS[section]:
                count += await cache.delete_pattern_or_raise(pattern)
            print(f"{section}: {count} cached entries removed")
    except Exception as exc:
        print(f"Failed while clearing the cache: {exc}", file=sys.stderr)
        _postpone(sections)
        return 1
    return 0


@contextmanager
def section_changing(section: str) -> Iterator[None]:
    """For scripts that write to MySQL directly: like cache.changing, without an event loop."""
    patterns = list(CACHE_SECTIONS[section])
    token = pending_clears.begin(patterns)
    try:
        yield
    finally:
        due = pending_clears.finish(token, patterns)
        if clear_sections([section]) == 0:
            pending_clears.done([due])


def clear_sections(sections: List[str]) -> int:
    """Clear the named sections and report on the console. Returns 0 if cleared, 1 if not."""
    return asyncio.run(_clear(sections))

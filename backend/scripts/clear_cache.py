"""
Clear cached website data after importing straight into MySQL.

Edits made in the admin panel clear the cache themselves; direct SQL imports cannot, so run this
once the import has been committed. Login rate limits and other Redis data are left alone.

Usage (from the project root, with the same .env / REDIS_URL as the server):
  python backend/scripts/clear_cache.py --all
  python backend/scripts/clear_cache.py hotels flights

Exit code: 0 = cleared, 1 = Redis unreachable or failed (nothing can be assumed cleared).
Browsers and CDNs keep their own copies for the times set by the HTTP_CACHE_* settings.
"""

import argparse
import asyncio
import sys
from pathlib import Path
from typing import List, Optional

BACKEND_SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(BACKEND_SRC))

from flight_aggregator.cache.redis_cache import RedisCache
from flight_aggregator.cache.sections import CACHE_SECTIONS
from flight_aggregator.core.config import settings


async def clear_sections(sections: List[str]) -> int:
    cache = RedisCache(settings.REDIS_URL)
    if settings.CACHE_BACKEND == "memory" or not await cache.health_check():
        reason = "CACHE_BACKEND=memory" if settings.CACHE_BACKEND == "memory" else "Redis is not reachable"
        print(
            f"Nothing cleared: {reason}. A server using the in-memory cache keeps it inside its own "
            "process; restart the server to clear it.",
            file=sys.stderr,
        )
        return 1
    try:
        for section in sections:
            count = 0
            for pattern in CACHE_SECTIONS[section]:
                count += await cache.delete_pattern_or_raise(pattern)
            print(f"{section}: {count} cached entries removed")
    except Exception as exc:
        print(f"Failed while clearing the cache: {exc}", file=sys.stderr)
        return 1
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Clear cached website data after a direct MySQL import.")
    parser.add_argument("sections", nargs="*", metavar="section", help=f"One or more of: {', '.join(CACHE_SECTIONS)}")
    parser.add_argument("--all", action="store_true", help="Clear every section")
    args = parser.parse_args(argv)

    unknown = [s for s in args.sections if s not in CACHE_SECTIONS]
    if unknown:
        parser.error(f"unknown section: {', '.join(unknown)} (choose from {', '.join(CACHE_SECTIONS)})")
    if args.all == bool(args.sections):
        parser.error("give either --all or one or more sections")
    return asyncio.run(clear_sections(list(CACHE_SECTIONS) if args.all else args.sections))


if __name__ == "__main__":
    sys.exit(main())

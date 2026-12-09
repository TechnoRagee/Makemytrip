"""
Standalone CLI runner for the Scheduled Fare Refresher.
Can be executed directly from crontab, Windows Task Scheduler, or CI pipelines.
Usage:
    python scripts/run_refresher.py --days 3
"""

import argparse
import asyncio
from flight_aggregator.core.database import init_db
from flight_aggregator.core.logging import logger
from flight_aggregator.services.refresher_service import FareRefresherService


async def main():
    parser = argparse.ArgumentParser(description="Run Scheduled Fare Refresher")
    parser.add_argument("--days", type=int, default=3, help="Number of days ahead to refresh (default: 3)")
    args = parser.parse_args()

    logger.info("Initializing database...")
    await init_db()

    logger.info(f"Triggering fare refresh for top routes ({args.days} days ahead)...")
    stats = await FareRefresherService.refresh_all_routes(days_ahead=args.days)
    logger.info(f"Refresh completed! Results: {stats}")


if __name__ == "__main__":
    asyncio.run(main())

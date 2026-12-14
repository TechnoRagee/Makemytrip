"""
Scheduled Fare Refresher Service.
Periodically refreshes flight fares for high-demand routes and updates cache and database.
"""

import asyncio
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy import func, select

from flight_aggregator.core.config import settings
from flight_aggregator.core.database import AsyncSessionFactory
from flight_aggregator.core.logging import logger
from flight_aggregator.cache import get_cache
from flight_aggregator.workers import get_job_queue
from flight_aggregator.schemas.search import FlightSearchRequest
from flight_aggregator.schemas.common import CabinClass
from flight_aggregator.models.fare import FlightFare
from flight_aggregator.models.search import CollectionRun


class FareRefresherService:
    _last_run: Optional[datetime] = None
    _last_stats: Optional[Dict[str, Any]] = None
    _is_running_cycle: bool = False
    _background_task: Optional[asyncio.Task] = None
    _cycle_locks: Dict[int, asyncio.Lock] = {}

    @classmethod
    def _get_cycle_lock(cls) -> asyncio.Lock:
        loop_id = id(asyncio.get_running_loop())
        lock = cls._cycle_locks.get(loop_id)
        if lock is None:
            lock = asyncio.Lock()
            cls._cycle_locks[loop_id] = lock
            if len(cls._cycle_locks) > 16:
                oldest = next(iter(cls._cycle_locks))
                if oldest != loop_id:
                    cls._cycle_locks.pop(oldest, None)
        return lock

    @classmethod
    async def refresh_all_routes(cls, days_ahead: Optional[int] = None) -> Dict[str, Any]:
        """
        Executes a complete refresh cycle across all configured top routes.
        Returns execution statistics.
        """
        if not settings.MOCK_DATA_ENABLED:
            # The refresher re-collects fares through the (mock-backed) sources; with synthetic
            # data disabled it would only write generated fares, so it does nothing.
            logger.info("Fare refresh skipped: MOCK_DATA_ENABLED is false (no real fare source configured).")
            return {"status": "skipped", "message": "No real fare source is configured; generated fares are disabled."}
        lock = cls._get_cycle_lock()
        if lock.locked() or cls._is_running_cycle:
            return {"status": "already_running", "message": "A refresh cycle is currently in progress."}

        async with lock:
            if cls._is_running_cycle:
                return {"status": "already_running", "message": "A refresh cycle is currently in progress."}

            cls._is_running_cycle = True
            start_time = time.time()
            logger.info("Starting scheduled fare refresh cycle for top routes...")

            days = days_ahead or settings.SCHEDULED_DAYS_AHEAD
            routes = settings.target_routes
            queue = get_job_queue()
            cache = await get_cache()

            total_dispatched = 0
            successful_jobs = 0
            failed_jobs = 0
            today = date.today()

            try:
                for origin, dest in routes:
                    for day_offset in range(1, days + 1):
                        target_date = today + timedelta(days=day_offset)
                        req = FlightSearchRequest(
                            origin=origin,
                            destination=dest,
                            departure_date=target_date,
                            passengers=1,
                            cabin_class=CabinClass.ECONOMY,
                        )

                        try:
                            job_id = await queue.enqueue_search(req, source_name=settings.DEFAULT_SOURCE)
                            total_dispatched += 1
                            # Wait for completion up to 10s per route
                            status = await queue.wait_for_completion(job_id, timeout_seconds=10.0)
                            if status.get("status") == "COMPLETED":
                                successful_jobs += 1
                                # Invalidate all cached variations for this route search
                                await cache.delete_pattern(f"flight_search:{req.search_hash}:*")
                            else:
                                failed_jobs += 1
                        except Exception as e:
                            logger.error(f"Failed refresh for {origin}->{dest} on {target_date}: {e}")
                            failed_jobs += 1

                duration_seconds = round(time.time() - start_time, 2)
                cls._last_run = datetime.now(timezone.utc)
                cls._last_stats = {
                    "routes_monitored": len(routes),
                    "total_queries_dispatched": total_dispatched,
                    "successful_updates": successful_jobs,
                    "failed_updates": failed_jobs,
                    "duration_seconds": duration_seconds,
                    "completed_at": cls._last_run.isoformat(),
                }

                logger.info(
                    f"Fare refresh cycle completed in {duration_seconds}s. "
                    f"Success: {successful_jobs}/{total_dispatched}."
                )
                return cls._last_stats

            finally:
                cls._is_running_cycle = False

    @classmethod
    async def get_scheduler_status(cls) -> Dict[str, Any]:
        """Returns operational metrics and status of the fare scheduler."""
        async with AsyncSessionFactory() as session:
            total_fares = (await session.execute(select(func.count(FlightFare.id)))).scalar() or 0
            total_runs = (await session.execute(select(func.count(CollectionRun.id)))).scalar() or 0

        next_run = None
        if cls._last_run:
            next_run = (cls._last_run + timedelta(hours=settings.SCHEDULER_INTERVAL_HOURS)).isoformat()

        return {
            "scheduler_enabled": settings.SCHEDULER_ENABLED,
            "interval_hours": settings.SCHEDULER_INTERVAL_HOURS,
            "is_cycle_running": cls._is_running_cycle,
            "monitored_routes": [f"{o}-{d}" for o, d in settings.target_routes],
            "days_ahead": settings.SCHEDULED_DAYS_AHEAD,
            "last_run": cls._last_run.isoformat() if cls._last_run else None,
            "next_run": next_run,
            "last_stats": cls._last_stats,
            "total_historical_fares_recorded": total_fares,
            "total_collection_runs": total_runs,
        }

    @classmethod
    def start_background_loop(cls):
        """Launches the periodic background loop task."""
        if not settings.SCHEDULER_ENABLED:
            logger.info("Fare refresher scheduler is disabled via settings.")
            return
        if not settings.MOCK_DATA_ENABLED:
            logger.info("Fare refresher scheduler not started: MOCK_DATA_ENABLED is false.")
            return

        if cls._background_task is None or cls._background_task.done():
            cls._background_task = asyncio.create_task(cls._scheduler_loop())
            logger.info(
                f"Fare refresher background loop started. Interval: {settings.SCHEDULER_INTERVAL_HOURS} hours."
            )

    @classmethod
    def stop_background_loop(cls):
        """Stops the periodic background loop task."""
        if cls._background_task and not cls._background_task.done():
            cls._background_task.cancel()
            logger.info("Fare refresher background loop cancelled.")

    @classmethod
    async def _scheduler_loop(cls):
        interval_seconds = settings.SCHEDULER_INTERVAL_HOURS * 3600
        # Initial polite warm-up delay of 15 seconds after app startup
        await asyncio.sleep(15)

        while True:
            try:
                await cls.refresh_all_routes()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Unexpected error in fare refresher scheduler loop: {e}", exc_info=True)

            try:
                await asyncio.sleep(interval_seconds)
            except asyncio.CancelledError:
                break

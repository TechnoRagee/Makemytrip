"""
Celery Worker application for production and containerized environments.
Uses Redis broker and SQLAlchemy result backend.
"""

from typing import Dict, Any
from flight_aggregator.core.config import settings
from flight_aggregator.core.logging import logger

try:
    from celery import Celery
    HAS_CELERY = True
except ImportError:
    HAS_CELERY = False

if HAS_CELERY:
    celery_app = Celery(
        "flight_aggregator",
        broker=settings.REDIS_URL,
        backend=settings.REDIS_URL,
    )
    celery_app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        task_track_started=True,
        task_time_limit=120,
    )

    @celery_app.task(bind=True, max_retries=3)
    def collect_flights_task(self, search_dict: Dict[str, Any], source_name: str = "mock"):
        """Celery task entry point."""
        import asyncio
        from pydantic import ValidationError
        from flight_aggregator.schemas.search import FlightSearchRequest
        from flight_aggregator.workers.async_queue import AsyncIOJobQueue

        logger.info(f"Celery task {self.request.id} executing for {search_dict.get('origin')} -> {search_dict.get('destination')}")
        try:
            req = FlightSearchRequest.model_validate(search_dict)
        except ValidationError as val_err:
            logger.error(f"Celery task {self.request.id} rejected invalid payload: {val_err}")
            raise

        queue = AsyncIOJobQueue(concurrency=1)
        job_id = str(self.request.id or "celery-task")
        queue._jobs[job_id] = {"job_id": job_id, "status": "RUNNING"}
        try:
            return asyncio.run(queue._process_job(job_id, req, source_name))
        except Exception as exc:
            logger.error(f"Celery task {job_id} failed: {exc}")
            raise self.retry(exc=exc, countdown=2 ** self.request.retries)
else:
    celery_app = None

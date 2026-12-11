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


async def run_collection_job_with_scoped_engine(job_id: str, req, source_name: str = "mock"):
    """
    Run one collection job on the CURRENT event loop with an engine owned by this job.

    Celery runs each task via asyncio.run(), i.e. on a brand-new event loop. The
    module-level pooled engine keeps connections bound to the loop that opened them, so
    reusing it across tasks breaks later tasks. This creates a pool-less engine for the
    job and disposes it on the same loop before returning. (Redis clients are already
    per-loop in RedisCache.)
    """
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool
    from flight_aggregator.workers.async_queue import AsyncIOJobQueue

    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    try:
        session_factory = async_sessionmaker(
            bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
        )
        queue = AsyncIOJobQueue(concurrency=1, session_factory=session_factory)
        queue._jobs[job_id] = {"job_id": job_id, "status": "RUNNING"}
        return await queue._process_job(job_id, req, source_name)
    finally:
        await engine.dispose()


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

        logger.info(f"Celery task {self.request.id} executing for {search_dict.get('origin')} -> {search_dict.get('destination')}")
        try:
            req = FlightSearchRequest.model_validate(search_dict)
        except ValidationError as val_err:
            logger.error(f"Celery task {self.request.id} rejected invalid payload: {val_err}")
            raise

        job_id = str(self.request.id or "celery-task")
        try:
            return asyncio.run(run_collection_job_with_scoped_engine(job_id, req, source_name))
        except Exception as exc:
            logger.error(f"Celery task {job_id} failed: {exc}")
            raise self.retry(exc=exc, countdown=2 ** self.request.retries)
else:
    celery_app = None

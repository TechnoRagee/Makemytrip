"""
In-process asynchronous job queue using bounded asyncio.Queue.
Provides scalable concurrent worker processing with timeouts, exponential backoff, and graceful shutdown.
"""

import asyncio
from collections import OrderedDict
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy import select

from flight_aggregator.core.config import settings
from flight_aggregator.core.database import AsyncSessionFactory
from flight_aggregator.core.logging import logger
from flight_aggregator.models.search import DataSource, CollectionRun
from flight_aggregator.schemas.search import FlightSearchRequest
from flight_aggregator.sources import get_source
from flight_aggregator.pipeline.storage import PipelineStorage
from flight_aggregator.workers.base import BaseJobQueue


class AsyncIOJobQueue(BaseJobQueue):
    _MAX_RETAINED_JOBS = 500
    _JOB_RETENTION_SECONDS = 3600.0

    def __init__(self, concurrency: int = 4, max_queue_size: int = 200, session_factory=None):
        self.concurrency = max(1, concurrency)
        self.max_queue_size = max(10, max_queue_size)
        # Optional injected async_sessionmaker (e.g. a task-scoped engine in Celery, where every
        # task runs on a fresh event loop). Defaults to the module-level factory, looked up at
        # call time so it can still be swapped by tests.
        self._session_factory = session_factory
        self._queue: Optional[asyncio.Queue] = None
        self._jobs: OrderedDict[str, Dict[str, Any]] = OrderedDict()
        self._events: Dict[str, asyncio.Event] = {}
        self._worker_tasks: List[asyncio.Task] = []
        self._workers_started = False
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def _new_session(self):
        return (self._session_factory or AsyncSessionFactory)()

    def _prune_old_jobs(self) -> None:
        cutoff = time.time() - self._JOB_RETENTION_SECONDS
        stale_ids = [
            jid for jid, info in self._jobs.items()
            if info.get("status") in ("COMPLETED", "FAILED")
            and float(info.get("_updated_ts", cutoff + 1)) < cutoff
        ]
        for jid in stale_ids:
            self._jobs.pop(jid, None)
            self._events.pop(jid, None)

        while len(self._jobs) > self._MAX_RETAINED_JOBS:
            oldest_id, _ = self._jobs.popitem(last=False)
            self._events.pop(oldest_id, None)

    async def _ensure_workers(self):
        current_loop = asyncio.get_running_loop()
        if not self._workers_started or self._loop != current_loop:
            if self._worker_tasks:
                for task in self._worker_tasks:
                    if not task.done():
                        task.cancel()
                self._worker_tasks.clear()
            self._loop = current_loop
            self._queue = asyncio.Queue(maxsize=self.max_queue_size)
            self._worker_tasks = [
                asyncio.create_task(self._worker_loop(i), name=f"flight_job_worker_{i}")
                for i in range(self.concurrency)
            ]
            self._workers_started = True
            logger.info(
                f"Started {self.concurrency} AsyncIO background collection workers "
                f"(max_queue_size={self.max_queue_size})."
            )

    async def shutdown(self) -> None:
        """Gracefully cancel worker tasks during application shutdown."""
        if self._loop is not None and self._loop is not asyncio.get_running_loop():
            # Workers belong to a different event loop: they can only be awaited (and
            # safely cancelled) from that loop. Awaiting them here raises "Future attached
            # to a different loop". _ensure_workers() rebuilds workers whenever it is used
            # from a new loop, so leaving them to their own loop's shutdown is safe.
            logger.info("Job queue shutdown skipped: workers belong to another event loop.")
            return
        tasks = [t for t in self._worker_tasks if not t.done()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._worker_tasks.clear()
        self._workers_started = False
        self._queue = None
        self._loop = None

    async def _worker_loop(self, worker_id: int):
        queue = self._queue
        if queue is None:
            return
        while True:
            try:
                job_id, request, source_name = await queue.get()
            except asyncio.CancelledError:
                break

            try:
                self._jobs[job_id]["status"] = "RUNNING"
                self._jobs[job_id]["_updated_ts"] = time.time()
                await self._process_job(job_id, request, source_name)
            except asyncio.CancelledError:
                self._jobs[job_id]["status"] = "FAILED"
                self._jobs[job_id]["error"] = "Worker shutdown cancelled job"
                self._jobs[job_id]["_updated_ts"] = time.time()
                raise
            except Exception as e:
                logger.error(f"Worker {worker_id} encountered fatal error on job {job_id}: {e}")
                self._jobs[job_id]["status"] = "FAILED"
                self._jobs[job_id]["error"] = str(e)
                self._jobs[job_id]["_updated_ts"] = time.time()
            finally:
                if job_id in self._events:
                    self._events[job_id].set()
                self._prune_old_jobs()
                queue.task_done()

    async def _process_job(self, job_id: str, request: FlightSearchRequest, source_name: Optional[str]):
        start_time = time.time()
        if not settings.MOCK_DATA_ENABLED:
            # Defence in depth: never write generated rows when synthetic data is disabled.
            raise RuntimeError("Collection refused: MOCK_DATA_ENABLED is false (all sources are mock-backed)")
        source = get_source(source_name or "mock")
        logger.info(f"Processing job {job_id} using source {source.name} for {request.origin}->{request.destination}")

        async with self._new_session() as session:
            # Look up or create DataSource
            ds_stmt = select(DataSource).where(DataSource.name == source.name)
            res = await session.execute(ds_stmt)
            ds = res.scalar_one_or_none()
            if not ds:
                ds = DataSource(
                    name=source.name,
                    source_type=source.source_type,
                    confidence_score=source.confidence_score,
                )
                session.add(ds)
                await session.flush()

            # Create CollectionRun
            run = CollectionRun(
                data_source_id=ds.id,
                search_hash=request.search_hash,
                status="RUNNING",
            )
            session.add(run)
            await session.commit()
            run_id = run.id

        # Execute collection with bounded timeout & exponential backoff retry (up to 3 attempts)
        max_retries = 3
        collect_timeout = float(max(1, settings.COLLECTION_TIMEOUT_SECONDS))
        batch = None
        last_error = None

        for attempt in range(1, max_retries + 1):
            try:
                batch = await asyncio.wait_for(source.collect(request), timeout=collect_timeout)
                break
            except Exception as e:
                last_error = e
                backoff = 0.5 * (2 ** (attempt - 1))
                logger.warning(f"Collection attempt {attempt}/{max_retries} failed: {e}. Backing off {backoff:.1f}s")
                await asyncio.sleep(backoff)

        if not batch:
            # Mark collection run as failed
            async with self._new_session() as session:
                run = await session.get(CollectionRun, run_id)
                if run:
                    run.status = "FAILED"
                    run.error_message = str(last_error)
                    run.completed_at = datetime.now(timezone.utc)
                    await session.commit()
            self._jobs[job_id]["status"] = "FAILED"
            self._jobs[job_id]["error"] = str(last_error)
            self._jobs[job_id]["_updated_ts"] = time.time()
            return

        # Process through normalization pipeline & save
        async with self._new_session() as session:
            persisted, rejected = await PipelineStorage.process_and_store_batch(
                session=session,
                batch=batch,
                collection_run_id=run_id,
            )
            duration_ms = int((time.time() - start_time) * 1000)
            run = await session.get(CollectionRun, run_id)
            if run:
                run.status = "COMPLETED"
                run.records_collected = persisted
                run.duration_ms = duration_ms
                run.completed_at = datetime.now(timezone.utc)
            await session.commit()

        self._jobs[job_id]["status"] = "COMPLETED"
        self._jobs[job_id]["persisted"] = persisted
        self._jobs[job_id]["duration_ms"] = duration_ms
        self._jobs[job_id]["_updated_ts"] = time.time()
        logger.info(f"Job {job_id} completed successfully in {duration_ms}ms ({persisted} persisted).")

    async def enqueue_search(self, request: FlightSearchRequest, source_name: Optional[str] = None) -> str:
        await self._ensure_workers()
        if self._queue is None:
            raise RuntimeError("Job queue failed to initialize.")
        job_id = str(uuid.uuid4())
        self._jobs[job_id] = {
            "job_id": job_id,
            "status": "PENDING",
            "enqueued_at": datetime.now(timezone.utc).isoformat(),
            "_updated_ts": time.time(),
        }
        self._events[job_id] = asyncio.Event()
        try:
            await asyncio.wait_for(self._queue.put((job_id, request, source_name)), timeout=2.0)
        except asyncio.TimeoutError as exc:
            self._jobs.pop(job_id, None)
            self._events.pop(job_id, None)
            raise RuntimeError("Collection job queue is temporarily saturated; try again later.") from exc
        return job_id

    async def get_job_status(self, job_id: str) -> Dict[str, Any]:
        info = self._jobs.get(job_id)
        if info is None:
            return {"job_id": job_id, "status": "NOT_FOUND"}
        return {k: v for k, v in info.items() if not k.startswith("_")}

    async def wait_for_completion(self, job_id: str, timeout_seconds: float = 10.0) -> Dict[str, Any]:
        if job_id not in self._events:
            return await self.get_job_status(job_id)
        try:
            await asyncio.wait_for(self._events[job_id].wait(), timeout=timeout_seconds)
        except asyncio.TimeoutError:
            logger.warning(f"Job {job_id} wait timed out after {timeout_seconds}s")
        return await self.get_job_status(job_id)

"""
Worker Queue module and factory.
"""

from typing import Optional
from flight_aggregator.core.config import settings
from flight_aggregator.workers.base import BaseJobQueue
from flight_aggregator.workers.async_queue import AsyncIOJobQueue

_queue_instance: Optional[BaseJobQueue] = None


def get_job_queue() -> BaseJobQueue:
    """Returns singleton job queue instance."""
    global _queue_instance
    if _queue_instance is None:
        _queue_instance = AsyncIOJobQueue(concurrency=settings.WORKER_CONCURRENCY)
    return _queue_instance


__all__ = ["BaseJobQueue", "AsyncIOJobQueue", "get_job_queue"]

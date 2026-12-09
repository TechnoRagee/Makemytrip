"""
Base Job Queue interface and job status definition.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional
from flight_aggregator.schemas.search import FlightSearchRequest


class BaseJobQueue(ABC):
    @abstractmethod
    async def enqueue_search(self, request: FlightSearchRequest, source_name: Optional[str] = None) -> str:
        """
        Enqueues a flight search collection job.
        Returns unique job_id.
        """
        pass

    @abstractmethod
    async def get_job_status(self, job_id: str) -> Dict[str, Any]:
        """
        Returns status dictionary for the given job_id:
        { "job_id": ..., "status": "PENDING"|"RUNNING"|"COMPLETED"|"FAILED", "result": ... }
        """
        pass

    @abstractmethod
    async def wait_for_completion(self, job_id: str, timeout_seconds: float = 10.0) -> Dict[str, Any]:
        """
        Waits for job completion up to timeout_seconds.
        """
        pass

    async def shutdown(self) -> None:
        """Gracefully shut down background workers if applicable."""
        return None

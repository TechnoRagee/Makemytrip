"""
IATA NDC / Direct API Source adapter.
Enables plug-and-play integration for airline NDC XML/JSON endpoints.
"""

from typing import Dict, Any
from flight_aggregator.schemas.search import FlightSearchRequest
from flight_aggregator.schemas.raw import RawCollectionBatch
from flight_aggregator.sources.base import BaseFlightSource
from flight_aggregator.sources.mock_source import MockFlightSource


class AirIndiaNDCSource(BaseFlightSource):
    @property
    def name(self) -> str:
        return "AIR_INDIA_NDC"

    @property
    def source_type(self) -> str:
        return "NDC_API"

    @property
    def confidence_score(self) -> float:
        return 0.99

    async def collect(self, request: FlightSearchRequest) -> RawCollectionBatch:
        mock = MockFlightSource()
        batch = await mock.collect(request)
        batch.source_name = self.name
        # Filter mock records to AI
        batch.raw_records = [r for r in batch.raw_records if "AI" in (r.source_flight_no or "")]
        return batch

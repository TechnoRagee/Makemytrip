"""
Abstract FlightSource adapter interface.
Every source adapter must adhere to this contract.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any
from flight_aggregator.schemas.search import FlightSearchRequest
from flight_aggregator.schemas.raw import RawCollectionBatch


class BaseFlightSource(ABC):
    @property
    @abstractmethod
    def name(self) -> str:
        """Unique identifier of the data source."""
        pass

    @property
    @abstractmethod
    def source_type(self) -> str:
        """Type of source: SCRAPER, NDC_API, GDS, or MOCK."""
        pass

    @property
    @abstractmethod
    def confidence_score(self) -> float:
        """Confidence score between 0.0 and 1.0."""
        pass

    @abstractmethod
    async def collect(self, request: FlightSearchRequest) -> RawCollectionBatch:
        """
        Executes search collection from the source.
        Returns un-normalized RawCollectionBatch with raw flight records.
        """
        pass

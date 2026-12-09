"""
Schemas module index.
"""

from flight_aggregator.schemas.common import (
    CabinClass,
    FlightStatusEnum,
    CurrencyEnum,
    SortBy,
    PaginatedResponse,
)
from flight_aggregator.schemas.flight import (
    AirlineDTO,
    AirportDTO,
    AircraftDTO,
    FareDTO,
    FlightDetailDTO,
)
from flight_aggregator.schemas.search import (
    FlightSearchRequest,
    FlightSearchResponse,
    SearchMetadata,
)
from flight_aggregator.schemas.raw import (
    RawFlightItem,
    RawCollectionBatch,
)

__all__ = [
    "CabinClass",
    "FlightStatusEnum",
    "CurrencyEnum",
    "SortBy",
    "PaginatedResponse",
    "AirlineDTO",
    "AirportDTO",
    "AircraftDTO",
    "FareDTO",
    "FlightDetailDTO",
    "FlightSearchRequest",
    "FlightSearchResponse",
    "SearchMetadata",
    "RawFlightItem",
    "RawCollectionBatch",
]

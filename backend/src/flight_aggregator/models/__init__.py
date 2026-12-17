"""
SQLAlchemy ORM Models Registry.
Imports all models to ensure complete metadata registration.
"""

from flight_aggregator.models.base import TimeStampedModel
from flight_aggregator.models.aviation import Airline, Airport, Aircraft, Route
from flight_aggregator.models.flight import Flight, FlightSchedule, FlightStatus
from flight_aggregator.models.fare import FareClass, FlightFare
from flight_aggregator.models.search import (
    DataSource,
    CollectionRun,
    RawDataArchive,
    SearchResult,
)
from flight_aggregator.models.railway import (
    RailwayStation,
    Train,
    TrainSchedule,
    TrainFare,
)
from flight_aggregator.models.bus import (
    BusOperator,
    BusService,
    BusBoardingPoint,
    BusFare,
)
from flight_aggregator.models.intracity_bus import (
    IntracityCitySummary,
    IntracityBusRoute,
)
from flight_aggregator.models.security import (
    AdminPasswordResetToken,
    AdminUser,
    AuditLog,
)

__all__ = [
    "TimeStampedModel",
    "Airline",
    "Airport",
    "Aircraft",
    "Route",
    "Flight",
    "FlightSchedule",
    "FlightStatus",
    "FareClass",
    "FlightFare",
    "DataSource",
    "CollectionRun",
    "RawDataArchive",
    "SearchResult",
    "RailwayStation",
    "Train",
    "TrainSchedule",
    "TrainFare",
    "BusOperator",
    "BusService",
    "BusBoardingPoint",
    "BusFare",
    "IntracityCitySummary",
    "IntracityBusRoute",
    "AdminUser",
    "AuditLog",
    "AdminPasswordResetToken",
]

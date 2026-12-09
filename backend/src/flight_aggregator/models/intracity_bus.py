"""
Intracity public bus transport models: IntracityCitySummary and IntracityBusRoute.
Covers municipal public transit bus routes and fleet counts across Indian Tier-1 metropolitan cities.
"""

from typing import Optional
from sqlalchemy import (
    Boolean,
    Float,
    Index,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column
from flight_aggregator.models.base import TimeStampedModel


class IntracityCitySummary(TimeStampedModel):
    __tablename__ = "intracity_city_summaries"

    city_name: Mapped[str] = mapped_column(String(60), unique=True, index=True, nullable=False)
    primary_operator: Mapped[str] = mapped_column(String(100), nullable=False)
    state: Mapped[str] = mapped_column(String(60), nullable=False)
    total_active_fleet: Mapped[int] = mapped_column(Integer, nullable=False)
    total_routes_count: Mapped[int] = mapped_column(Integer, nullable=False)
    electric_buses_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cng_buses_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    diesel_buses_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    daily_ridership_lakhs: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    average_fare_min: Mapped[float] = mapped_column(Float, default=5.0, nullable=False)
    fare_currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)


class IntracityBusRoute(TimeStampedModel):
    __tablename__ = "intracity_bus_routes"

    city: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    route_number: Mapped[str] = mapped_column(String(30), index=True, nullable=False)
    operator: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    origin_terminal: Mapped[str] = mapped_column(String(150), nullable=False)
    destination_terminal: Mapped[str] = mapped_column(String(150), nullable=False)
    distance_km: Mapped[float] = mapped_column(Float, nullable=False)
    bus_count: Mapped[int] = mapped_column(Integer, nullable=False)  # Active buses allocated/operating on route
    bus_type: Mapped[str] = mapped_column(String(60), default="ELECTRIC_AC", index=True, nullable=False)
    frequency_minutes: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    first_bus_time: Mapped[str] = mapped_column(String(10), default="05:30", nullable=False)
    last_bus_time: Mapped[str] = mapped_column(String(10), default="23:00", nullable=False)
    fare_min: Mapped[float] = mapped_column(Float, default=5.0, nullable=False)
    fare_max: Mapped[float] = mapped_column(Float, default=25.0, nullable=False)
    ac_fare_min: Mapped[Optional[float]] = mapped_column(Float, default=10.0, nullable=True)
    ac_fare_max: Mapped[Optional[float]] = mapped_column(Float, default=25.0, nullable=True)
    non_ac_fare_min: Mapped[Optional[float]] = mapped_column(Float, default=5.0, nullable=True)
    non_ac_fare_max: Mapped[Optional[float]] = mapped_column(Float, default=15.0, nullable=True)
    depot_name: Mapped[Optional[str]] = mapped_column(String(100), default="Central Regional Depot", nullable=True)
    reverse_direction: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    total_daily_trips: Mapped[Optional[int]] = mapped_column(Integer, default=120, nullable=True)
    departure_slots: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    major_stops: Mapped[str] = mapped_column(Text, nullable=False)
    is_high_frequency: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    __table_args__ = (
        Index("idx_intracity_route_lookup", "city", "route_number"),
        Index("idx_intracity_city_operator", "city", "operator"),
        Index("idx_intracity_route_depot", "city", "depot_name"),
    )

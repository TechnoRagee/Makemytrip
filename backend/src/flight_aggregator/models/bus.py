"""
Bus domain models: BusOperator, BusService, BusBoardingPoint, and BusFare.
"""

from datetime import datetime
from typing import List, Optional
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from flight_aggregator.models.base import TimeStampedModel, utc_now


class BusOperator(TimeStampedModel):
    __tablename__ = "bus_operators"

    name: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)  # e.g., "Zingbus", "IntrCity SmartBus"
    rating: Mapped[float] = mapped_column(Float, default=4.5, nullable=False)
    logo_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Relationships
    services = relationship("BusService", back_populates="operator", cascade="all, delete-orphan")


class BusService(TimeStampedModel):
    __tablename__ = "bus_services"

    service_number: Mapped[str] = mapped_column(String(30), index=True, nullable=False)  # e.g., "ZB-DEL-BOM-01"
    operator_id: Mapped[int] = mapped_column(Integer, ForeignKey("bus_operators.id", ondelete="CASCADE"), nullable=False)
    data_source_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("data_sources.id", ondelete="SET NULL"), nullable=True)

    origin_city: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    destination_city: Mapped[str] = mapped_column(String(100), index=True, nullable=False)

    bus_type: Mapped[str] = mapped_column(String(60), default="AC_SLEEPER", index=True, nullable=False)  # AC_SLEEPER, SEMI_SLEEPER, AC_SEATER, ELECTRIC_AC
    departure_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    arrival_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)

    amenities: Mapped[Optional[str]] = mapped_column(String(255), default="WiFi,Charging Point,Blanket,Water Bottle", nullable=True)
    live_tracking_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    __table_args__ = (
        Index("idx_bus_search", "origin_city", "destination_city", "departure_time"),
    )

    # Relationships
    operator = relationship("BusOperator", back_populates="services")
    boarding_points = relationship("BusBoardingPoint", back_populates="service", cascade="all, delete-orphan")
    fares = relationship("BusFare", back_populates="service", cascade="all, delete-orphan")


class BusBoardingPoint(TimeStampedModel):
    __tablename__ = "bus_boarding_points"

    service_id: Mapped[int] = mapped_column(Integer, ForeignKey("bus_services.id", ondelete="CASCADE"), nullable=False)
    point_type: Mapped[str] = mapped_column(String(20), default="BOARDING", nullable=False)  # BOARDING or DROPPING
    name: Mapped[str] = mapped_column(String(120), nullable=False)  # e.g., "Kashmere Gate", "Borivali West"
    landmark: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    scheduled_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    service = relationship("BusService", back_populates="boarding_points")


class BusFare(TimeStampedModel):
    __tablename__ = "bus_fares"

    service_id: Mapped[int] = mapped_column(Integer, ForeignKey("bus_services.id", ondelete="CASCADE"), nullable=False)
    fare_type: Mapped[str] = mapped_column(String(30), default="AC_SLEEPER", index=True, nullable=False)  # SEATER, SLEEPER_LOWER, SLEEPER_UPPER
    base_fare: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    taxes: Mapped[float] = mapped_column(Numeric(10, 2), default=0.0, nullable=False)
    total_fare: Mapped[float] = mapped_column(Numeric(10, 2), index=True, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)

    seats_available: Mapped[int] = mapped_column(Integer, default=12, nullable=False)
    window_seats_available: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, index=True, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True, nullable=False)

    # Relationships
    service = relationship("BusService", back_populates="fares")

"""
FareClass and FlightFare ORM models for pricing and historical fare tracking.
"""

from datetime import datetime, timezone
from typing import Optional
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


class FareClass(TimeStampedModel):
    __tablename__ = "fare_classes"

    code: Mapped[str] = mapped_column(String(20), index=True, nullable=False)  # e.g., "SAVER", "FLEXI", "BUSINESS"
    cabin_class: Mapped[str] = mapped_column(String(30), default="ECONOMY", index=True, nullable=False)  # ECONOMY, PREMIUM_ECONOMY, BUSINESS, FIRST
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    baggage_cabin: Mapped[str] = mapped_column(String(50), default="7 kg", nullable=False)
    baggage_checkin: Mapped[str] = mapped_column(String(50), default="15 kg", nullable=False)
    is_refundable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    cancellation_fee: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    change_fee: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # Relationships
    fares = relationship("FlightFare", back_populates="fare_class")


class FlightFare(TimeStampedModel):
    __tablename__ = "flight_fares"

    flight_id: Mapped[int] = mapped_column(Integer, ForeignKey("flights.id", ondelete="CASCADE"), nullable=False)
    fare_class_id: Mapped[int] = mapped_column(Integer, ForeignKey("fare_classes.id", ondelete="CASCADE"), nullable=False)
    
    # Financials (Using Numeric for precision)
    base_fare: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    taxes: Mapped[float] = mapped_column(Numeric(10, 2), default=0.00, nullable=False)
    total_fare: Mapped[float] = mapped_column(Numeric(10, 2), index=True, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)

    # Availability & Deep Links
    seats_available: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    booking_deep_link: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    
    # Historical tracking
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, index=True, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True, nullable=False)

    __table_args__ = (
        Index("idx_flight_fare_current", "flight_id", "is_current"),
        Index("idx_flight_fare_recorded", "flight_id", "recorded_at"),
    )

    # Relationships
    flight = relationship("Flight", back_populates="fares")
    fare_class = relationship("FareClass", back_populates="fares")

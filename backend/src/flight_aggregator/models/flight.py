"""
Flight, FlightSchedule, and FlightStatus ORM models.
"""

from datetime import datetime, time
from typing import List, Optional
from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Time,
    Text,
    Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from flight_aggregator.models.base import TimeStampedModel


class Flight(TimeStampedModel):
    __tablename__ = "flights"

    flight_number: Mapped[str] = mapped_column(String(20), index=True, nullable=False)  # e.g., "6E-204"
    airline_id: Mapped[int] = mapped_column(Integer, ForeignKey("airlines.id", ondelete="CASCADE"), nullable=False)
    route_id: Mapped[int] = mapped_column(Integer, ForeignKey("routes.id", ondelete="CASCADE"), nullable=False)
    aircraft_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("aircraft.id", ondelete="SET NULL"), nullable=True)
    data_source_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("data_sources.id", ondelete="SET NULL"), nullable=True)

    # Schedule & Timings in UTC
    departure_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    arrival_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)

    # Routing & Stops
    stops: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    stopover_airports: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)  # Comma separated IATA codes

    # Airport Terminals
    terminal_origin: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    terminal_destination: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    # Operational status & info
    flight_status: Mapped[str] = mapped_column(String(30), default="SCHEDULED", nullable=False)
    codeshare_info: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    __table_args__ = (
        Index("idx_flight_search", "route_id", "departure_time"),
        Index("idx_flight_number_date", "flight_number", "departure_time"),
    )

    # Relationships
    airline = relationship("Airline", back_populates="flights")
    route = relationship("Route", back_populates="flights")
    aircraft = relationship("Aircraft", back_populates="flights")
    data_source = relationship("DataSource")
    fares = relationship("FlightFare", back_populates="flight", cascade="all, delete-orphan")
    statuses = relationship("FlightStatus", back_populates="flight", cascade="all, delete-orphan")


class FlightSchedule(TimeStampedModel):
    __tablename__ = "flight_schedules"

    flight_number: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    airline_id: Mapped[int] = mapped_column(Integer, ForeignKey("airlines.id", ondelete="CASCADE"), nullable=False)
    route_id: Mapped[int] = mapped_column(Integer, ForeignKey("routes.id", ondelete="CASCADE"), nullable=False)
    
    # 1=Monday ... 7=Sunday e.g. "1,2,3,4,5,6,7" or "Mon,Tue,Wed,Thu,Fri,Sat,Sun"
    days_of_week: Mapped[str] = mapped_column(String(100), default="1,2,3,4,5,6,7", nullable=False)
    scheduled_departure: Mapped[time] = mapped_column(Time, nullable=False)
    scheduled_arrival: Mapped[time] = mapped_column(Time, nullable=False)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_to: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class FlightStatus(TimeStampedModel):
    __tablename__ = "flight_status"

    flight_id: Mapped[int] = mapped_column(Integer, ForeignKey("flights.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="ON_TIME", nullable=False)  # ON_TIME, DELAYED, CANCELLED, LANDED
    actual_departure: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    actual_arrival: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    delay_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    terminal: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    gate: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Relationships
    flight = relationship("Flight", back_populates="statuses")

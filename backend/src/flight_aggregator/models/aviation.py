"""
Aviation reference models: Airline, Airport, Aircraft, Route.
"""

from typing import List, Optional
from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from flight_aggregator.models.base import TimeStampedModel


class Airline(TimeStampedModel):
    __tablename__ = "airlines"

    iata_code: Mapped[str] = mapped_column(String(3), unique=True, index=True, nullable=False)
    icao_code: Mapped[Optional[str]] = mapped_column(String(4), unique=True, index=True, nullable=True)
    name: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    country: Mapped[str] = mapped_column(String(60), default="India", nullable=False)
    logo_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Relationships
    flights = relationship("Flight", back_populates="airline", cascade="all, delete-orphan")


class Airport(TimeStampedModel):
    __tablename__ = "airports"

    iata_code: Mapped[str] = mapped_column(String(3), unique=True, index=True, nullable=False)
    icao_code: Mapped[Optional[str]] = mapped_column(String(4), unique=True, index=True, nullable=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    city: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    country: Mapped[str] = mapped_column(String(60), default="India", nullable=False)
    timezone: Mapped[str] = mapped_column(String(50), default="Asia/Kolkata", nullable=False)
    latitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    longitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # Relationships
    origin_routes = relationship("Route", foreign_keys="Route.origin_airport_id", back_populates="origin_airport")
    destination_routes = relationship("Route", foreign_keys="Route.destination_airport_id", back_populates="destination_airport")


class Aircraft(TimeStampedModel):
    __tablename__ = "aircraft"

    model: Mapped[str] = mapped_column(String(100), index=True, nullable=False)  # e.g., "Airbus A321neo"
    manufacturer: Mapped[str] = mapped_column(String(100), default="Airbus", nullable=False)
    code: Mapped[Optional[str]] = mapped_column(String(10), unique=True, index=True, nullable=True)  # e.g., "32Q"

    # Relationships
    flights = relationship("Flight", back_populates="aircraft")


class Route(TimeStampedModel):
    __tablename__ = "routes"

    origin_airport_id: Mapped[int] = mapped_column(Integer, ForeignKey("airports.id", ondelete="CASCADE"), nullable=False)
    destination_airport_id: Mapped[int] = mapped_column(Integer, ForeignKey("airports.id", ondelete="CASCADE"), nullable=False)
    distance_km: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    __table_args__ = (
        UniqueConstraint("origin_airport_id", "destination_airport_id", name="uq_route_origin_destination"),
        Index("idx_route_origin_dest", "origin_airport_id", "destination_airport_id"),
    )

    # Relationships
    origin_airport = relationship("Airport", foreign_keys=[origin_airport_id], back_populates="origin_routes")
    destination_airport = relationship("Airport", foreign_keys=[destination_airport_id], back_populates="destination_routes")
    flights = relationship("Flight", back_populates="route", cascade="all, delete-orphan")

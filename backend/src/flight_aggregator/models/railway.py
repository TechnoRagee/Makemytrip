"""
Railway domain models: RailwayStation, Train, TrainSchedule, and TrainFare.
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


class RailwayStation(TimeStampedModel):
    __tablename__ = "railway_stations"

    station_code: Mapped[str] = mapped_column(String(10), unique=True, index=True, nullable=False)  # e.g., "NDLS", "MMCT"
    name: Mapped[str] = mapped_column(String(150), index=True, nullable=False)  # e.g., "New Delhi", "Mumbai Central"
    city: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    state: Mapped[str] = mapped_column(String(100), default="Delhi", nullable=False)
    zone: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # e.g., "NR", "WR", "SR"
    latitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    longitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # Relationships
    origin_schedules = relationship("TrainSchedule", foreign_keys="TrainSchedule.origin_station_id", back_populates="origin_station")
    destination_schedules = relationship("TrainSchedule", foreign_keys="TrainSchedule.destination_station_id", back_populates="destination_station")


class Train(TimeStampedModel):
    __tablename__ = "trains"

    train_number: Mapped[str] = mapped_column(String(10), unique=True, index=True, nullable=False)  # e.g., "12952", "20902"
    name: Mapped[str] = mapped_column(String(150), index=True, nullable=False)  # e.g., "Mumbai Rajdhani", "Vande Bharat Express"
    train_type: Mapped[str] = mapped_column(String(50), default="SUPERFAST", index=True, nullable=False)  # VANDE_BHARAT, RAJDHANI, SHATABDI, SUPERFAST, EXPRESS
    runs_on_days: Mapped[str] = mapped_column(String(30), default="1,2,3,4,5,6,7", nullable=False)  # 1=Mon ... 7=Sun

    # Relationships
    schedules = relationship("TrainSchedule", back_populates="train", cascade="all, delete-orphan")


class TrainSchedule(TimeStampedModel):
    __tablename__ = "train_schedules"

    train_id: Mapped[int] = mapped_column(Integer, ForeignKey("trains.id", ondelete="CASCADE"), nullable=False)
    origin_station_id: Mapped[int] = mapped_column(Integer, ForeignKey("railway_stations.id", ondelete="CASCADE"), nullable=False)
    destination_station_id: Mapped[int] = mapped_column(Integer, ForeignKey("railway_stations.id", ondelete="CASCADE"), nullable=False)
    data_source_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("data_sources.id", ondelete="SET NULL"), nullable=True)

    departure_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    arrival_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    distance_km: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    stops_count: Mapped[int] = mapped_column(Integer, default=5, nullable=False)

    __table_args__ = (
        Index("idx_train_schedule_search", "origin_station_id", "destination_station_id", "departure_time"),
    )

    # Relationships
    train = relationship("Train", back_populates="schedules")
    origin_station = relationship("RailwayStation", foreign_keys=[origin_station_id], back_populates="origin_schedules")
    destination_station = relationship("RailwayStation", foreign_keys=[destination_station_id], back_populates="destination_schedules")
    fares = relationship("TrainFare", back_populates="schedule", cascade="all, delete-orphan")


class TrainFare(TimeStampedModel):
    __tablename__ = "train_fares"

    schedule_id: Mapped[int] = mapped_column(Integer, ForeignKey("train_schedules.id", ondelete="CASCADE"), nullable=False)
    travel_class: Mapped[str] = mapped_column(String(10), index=True, nullable=False)  # 1A, 2A, 3A, 3E, SL, CC, EC, 2S
    quota: Mapped[str] = mapped_column(String(20), default="GENERAL", index=True, nullable=False)  # GENERAL, TATKAL, LADIES

    base_fare: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    taxes: Mapped[float] = mapped_column(Numeric(10, 2), default=0.0, nullable=False)
    total_fare: Mapped[float] = mapped_column(Numeric(10, 2), index=True, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)

    # Availability details e.g. "AVAILABLE-42", "RAC-12", "WL-5"
    availability_status: Mapped[str] = mapped_column(String(50), default="AVAILABLE", nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, index=True, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True, nullable=False)

    # Relationships
    schedule = relationship("TrainSchedule", back_populates="fares")

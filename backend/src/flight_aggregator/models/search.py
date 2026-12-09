"""
Search results, data sources, collection runs, and raw data archives models.
"""

from datetime import datetime, date
from typing import Optional
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from flight_aggregator.models.base import TimeStampedModel, utc_now


class DataSource(TimeStampedModel):
    __tablename__ = "data_sources"

    name: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)  # e.g., "MMT_PLAYWRIGHT", "AIR_INDIA_NDC", "MOCK_SOURCE"
    source_type: Mapped[str] = mapped_column(String(50), default="SCRAPER", nullable=False)  # SCRAPER, NDC_API, GDS, MOCK
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    rate_limit_per_min: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    confidence_score: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)

    # Relationships
    collection_runs = relationship("CollectionRun", back_populates="data_source")


class CollectionRun(TimeStampedModel):
    __tablename__ = "collection_runs"

    data_source_id: Mapped[int] = mapped_column(Integer, ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False)
    search_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="PENDING", index=True, nullable=False)  # PENDING, RUNNING, COMPLETED, FAILED
    records_collected: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    data_source = relationship("DataSource", back_populates="collection_runs")
    raw_archives = relationship("RawDataArchive", back_populates="collection_run")


class RawDataArchive(TimeStampedModel):
    """
    Stores raw response/data before normalization for debugging, auditing,
    and retroactive reprocessing per requirements 1.28 and 8.174.
    """
    __tablename__ = "raw_data_archives"

    collection_run_id: Mapped[int] = mapped_column(Integer, ForeignKey("collection_runs.id", ondelete="CASCADE"), nullable=False)
    search_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    source_name: Mapped[str] = mapped_column(String(100), nullable=False)
    raw_payload: Mapped[str] = mapped_column(Text, nullable=False)  # Stored as raw JSON string
    checksum: Mapped[str] = mapped_column(String(64), index=True, nullable=False)

    # Relationships
    collection_run = relationship("CollectionRun", back_populates="raw_archives")


class SearchResult(TimeStampedModel):
    __tablename__ = "search_results"

    search_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    origin: Mapped[str] = mapped_column(String(3), index=True, nullable=False)
    destination: Mapped[str] = mapped_column(String(3), index=True, nullable=False)
    departure_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    return_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    passengers: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    cabin_class: Mapped[str] = mapped_column(String(30), default="ECONOMY", nullable=False)
    flight_id: Mapped[int] = mapped_column(Integer, ForeignKey("flights.id", ondelete="CASCADE"), nullable=False)
    collection_run_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("collection_runs.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (
        Index("idx_search_results_query", "origin", "destination", "departure_date"),
    )

    # Relationships
    flight = relationship("Flight")
    collection_run = relationship("CollectionRun")

"""
Raw payload schemas for auditing, replay, and source archival.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class RawFlightItem(BaseModel):
    """Raw unnormalized flight record directly as delivered by the source."""
    source_airline: Optional[str] = None
    source_flight_no: Optional[str] = None
    source_origin: Optional[str] = None
    source_dest: Optional[str] = None
    source_dep_time: Optional[str] = None
    source_arr_time: Optional[str] = None
    source_duration_str: Optional[str] = None
    source_stops: Optional[int] = 0
    source_stopovers: Optional[List[str]] = Field(default_factory=list)
    source_aircraft: Optional[str] = None
    source_terminal_origin: Optional[str] = None
    source_terminal_dest: Optional[str] = None
    source_price: Optional[float] = None
    source_taxes: Optional[float] = None
    source_currency: Optional[str] = "INR"
    source_cabin_class: Optional[str] = "ECONOMY"
    source_fare_type: Optional[str] = "SAVER"
    source_baggage: Optional[str] = None
    source_refundable: Optional[bool] = False
    source_seats: Optional[int] = None
    source_deep_link: Optional[str] = None
    extra_fields: Dict[str, Any] = Field(default_factory=dict)


class RawCollectionBatch(BaseModel):
    """Batch containing the full collection response before normalization."""
    source_name: str
    search_params: Dict[str, Any]
    collected_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    raw_records: List[RawFlightItem]
    raw_response_text: Optional[str] = None
    checksum: str

"""
Multi-Modal cross-comparison schemas and trip rankings.
"""

from datetime import date, datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator


class TravelModeEnum(str, Enum):
    FLIGHT = "FLIGHT"
    TRAIN = "TRAIN"
    BUS = "BUS"


class MultiModalTripOption(BaseModel):
    mode: TravelModeEnum
    provider_name: str  # e.g., "IndiGo", "Mumbai Rajdhani", "Zingbus"
    service_identifier: str  # e.g., "6E-204", "12952", "ZB-DEL-BOM-01"
    origin_display: str
    destination_display: str
    departure_time: datetime
    arrival_time: datetime
    duration_minutes: int
    duration_formatted: str  # e.g., "2h 15m", "15h 50m", "24h 00m"
    starting_price: Optional[float] = None  # None: no published fare
    currency: str = "INR"
    availability_summary: str  # e.g., "9 seats left", "AVAILABLE-42", "18 Sleeper berths"
    deep_link: Optional[str] = None


class TripSummary(BaseModel):
    cheapest_mode: Optional[str] = None
    cheapest_price: Optional[float] = None
    fastest_mode: Optional[str] = None
    fastest_duration_minutes: Optional[int] = None
    total_options_found: int = 0
    breakdown_by_mode: Dict[str, int] = Field(default_factory=dict)


class MultiModalSearchResponse(BaseModel):
    origin: str
    destination: str
    travel_date: date
    summary: TripSummary
    ranked_options: List[MultiModalTripOption]

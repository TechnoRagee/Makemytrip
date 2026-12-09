"""
Pydantic v2 schemas for Intercity Buses.
"""

from datetime import date, datetime
from enum import Enum
from typing import Any, List, Optional
from pydantic import BaseModel, Field, field_validator


class BusTypeEnum(str, Enum):
    AC_SLEEPER = "AC_SLEEPER"
    SEMI_SLEEPER = "SEMI_SLEEPER"
    AC_SEATER = "AC_SEATER"
    ELECTRIC_AC = "ELECTRIC_AC"
    NON_AC_SLEEPER = "NON_AC_SLEEPER"


class BusOperatorDTO(BaseModel):
    name: str
    rating: float = 4.5
    logo_url: Optional[str] = None


class BoardingPointDTO(BaseModel):
    name: str
    landmark: Optional[str] = None
    time: Optional[datetime] = None


class BusFareDTO(BaseModel):
    id: Optional[int] = None
    fare_type: str  # AC_SLEEPER, SEATER, SLEEPER_LOWER, SLEEPER_UPPER
    base_fare: float
    total_fare: float
    currency: str = "INR"
    seats_available: int
    window_seats_available: int


class BusItemDTO(BaseModel):
    id: int
    service_number: str
    operator: BusOperatorDTO
    origin_city: str
    destination_city: str
    bus_type: str
    departure_time: datetime
    arrival_time: datetime
    duration_minutes: int
    amenities: List[str] = Field(default_factory=list)
    live_tracking_enabled: bool = True
    boarding_points: List[BoardingPointDTO] = Field(default_factory=list)
    dropping_points: List[BoardingPointDTO] = Field(default_factory=list)
    fares: List[BusFareDTO] = Field(default_factory=list)


class BusSearchRequest(BaseModel):
    origin: str = Field(..., description="Origin city (e.g. Delhi, Mumbai, Bengaluru)")
    destination: str = Field(..., description="Destination city (e.g. Mumbai, Jaipur, Manali)")
    travel_date: date = Field(..., description="Date of journey YYYY-MM-DD")
    bus_type: Optional[str] = Field(None, description="AC_SLEEPER, SEMI_SLEEPER, ELECTRIC_AC")
    operator: Optional[str] = Field(None, description="Operator name filter")
    page: int = Field(1, ge=1)
    page_size: int = Field(20, ge=1, le=100)

    @field_validator("origin", "destination", mode="before")
    @classmethod
    def sanitize_cities(cls, v: Any) -> str:
        return v.strip().title() if isinstance(v, str) else v

    @field_validator("bus_type", "operator", mode="before")
    @classmethod
    def sanitize_filters(cls, v: Any) -> Optional[str]:
        if isinstance(v, str):
            c = v.strip()
            return None if c.upper() in ("NULL", "NONE", "") else c
        return v


class BusSearchResponse(BaseModel):
    total_buses: int
    page: int
    page_size: int
    travel_date: date
    buses: List[BusItemDTO]

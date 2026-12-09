"""
Pydantic v2 schemas for Railways (IRCTC / Indian Railways).
"""

from datetime import date, datetime
from enum import Enum
from typing import Any, List, Optional
from pydantic import BaseModel, Field, field_validator


class TrainClassEnum(str, Enum):
    FIRST_AC = "1A"
    SECOND_AC = "2A"
    THIRD_AC = "3A"
    THIRD_AC_ECONOMY = "3E"
    SLEEPER = "SL"
    CHAIR_CAR = "CC"
    EXEC_CHAIR_CAR = "EC"
    SECOND_SITTING = "2S"


class QuotaEnum(str, Enum):
    GENERAL = "GENERAL"
    TATKAL = "TATKAL"
    LADIES = "LADIES"
    PREMIUM_TATKAL = "PREMIUM_TATKAL"


class StationDTO(BaseModel):
    station_code: str
    name: str
    city: str
    state: str = "India"


class TrainFareDTO(BaseModel):
    id: Optional[int] = None
    travel_class: str
    quota: str = "GENERAL"
    base_fare: float
    total_fare: float
    currency: str = "INR"
    availability_status: str  # e.g., "AVAILABLE-42", "RAC-8", "WL-15"


class TrainItemDTO(BaseModel):
    id: int
    train_number: str
    name: str
    train_type: str  # VANDE_BHARAT, RAJDHANI, SHATABDI, SUPERFAST, EXPRESS
    origin: StationDTO
    destination: StationDTO
    departure_time: datetime
    arrival_time: datetime
    duration_minutes: int
    distance_km: Optional[float] = None
    stops_count: int = 5
    fares: List[TrainFareDTO] = Field(default_factory=list)


class TrainSearchRequest(BaseModel):
    origin: str = Field(..., description="Origin station code (e.g. NDLS) or city (e.g. Delhi)")
    destination: str = Field(..., description="Destination station code (e.g. MMCT) or city (e.g. Mumbai)")
    travel_date: date = Field(..., description="Date of journey YYYY-MM-DD")
    travel_class: Optional[str] = Field(None, description="Optional class filter (1A, 2A, 3A, SL, CC)")
    quota: Optional[str] = Field(None, description="Optional quota (GENERAL, TATKAL)")
    page: int = Field(1, ge=1)
    page_size: int = Field(20, ge=1, le=100)

    @field_validator("origin", "destination", mode="before")
    @classmethod
    def sanitize_strings(cls, v: Any) -> str:
        return v.strip().upper() if isinstance(v, str) else v

    @field_validator("travel_class", "quota", mode="before")
    @classmethod
    def sanitize_filters(cls, v: Any) -> Optional[str]:
        if isinstance(v, str):
            c = v.strip().upper()
            return None if c in ("NULL", "NONE", "") else c
        return v


class TrainSearchResponse(BaseModel):
    total_trains: int
    page: int
    page_size: int
    travel_date: date
    trains: List[TrainItemDTO]

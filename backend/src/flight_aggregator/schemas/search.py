"""
Search request, response, and metadata schemas.
"""

from datetime import date, datetime
from typing import Any, List, Optional
from pydantic import BaseModel, Field, field_validator
from flight_aggregator.schemas.common import CabinClass, SortBy
from flight_aggregator.schemas.flight import FlightDetailDTO


class FlightSearchRequest(BaseModel):
    origin: str = Field(..., min_length=3, max_length=3, description="3-letter IATA origin airport code")
    destination: str = Field(..., min_length=3, max_length=3, description="3-letter IATA destination airport code")
    departure_date: date = Field(..., description="Departure date in YYYY-MM-DD")
    return_date: Optional[date] = Field(None, description="Optional return date for round trips")
    passengers: int = Field(1, ge=1, le=9, description="Number of passengers")
    cabin_class: CabinClass = Field(CabinClass.ECONOMY, description="Preferred cabin class")
    
    # Filters
    max_stops: Optional[int] = Field(None, ge=0, le=3, description="Filter by maximum number of stops")
    airlines: Optional[List[str]] = Field(None, description="Filter by airline IATA codes (e.g. ['6E', 'AI'])")
    max_price: Optional[float] = Field(None, gt=0, description="Filter by maximum total fare")
    
    # Sorting & Pagination
    sort_by: SortBy = Field(SortBy.PRICE_ASC, description="Sort order")
    page: int = Field(1, ge=1, description="Page number")
    page_size: int = Field(20, ge=1, le=100, description="Items per page")

    @field_validator("origin", "destination", mode="before")
    @classmethod
    def uppercase_iata(cls, v: str) -> str:
        return v.strip().upper() if isinstance(v, str) else v

    @field_validator("return_date", "max_stops", "max_price", mode="before")
    @classmethod
    def sanitize_null_strings(cls, v: Any) -> Any:
        if isinstance(v, str):
            cleaned = v.strip().lower()
            if cleaned in ("null", "none", "", "undefined"):
                return None
        return v

    @property
    def search_hash(self) -> str:
        """Deterministic cache and query hash key."""
        ret = f"{self.return_date}" if self.return_date else "none"
        return f"{self.origin}:{self.destination}:{self.departure_date}:{ret}:{self.passengers}:{self.cabin_class.value}"


class SearchMetadata(BaseModel):
    search_hash: str
    total_results: int
    page: int
    page_size: int
    total_pages: int
    cached: bool = False
    source_confidence: float = 1.0
    execution_time_ms: int = 0
    timestamp: datetime


class FlightSearchResponse(BaseModel):
    metadata: SearchMetadata
    flights: List[FlightDetailDTO]

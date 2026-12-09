"""
Flight, Airline, Airport, Aircraft, and Fare Data Transfer Objects.
"""

from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, Field
from flight_aggregator.schemas.common import CabinClass, FlightStatusEnum, CurrencyEnum


class AirlineDTO(BaseModel):
    iata_code: str
    name: str
    logo_url: Optional[str] = None
    country: str = "India"


class AirportDTO(BaseModel):
    iata_code: str
    name: str
    city: str
    country: str
    timezone: str = "Asia/Kolkata"


class AircraftDTO(BaseModel):
    model: str
    manufacturer: str
    code: Optional[str] = None


class FareDTO(BaseModel):
    id: Optional[int] = None
    fare_class_code: str
    cabin_class: CabinClass
    name: str
    base_fare: float
    taxes: float
    total_fare: float
    currency: CurrencyEnum
    baggage_cabin: str
    baggage_checkin: str
    is_refundable: bool
    seats_available: Optional[int] = None
    booking_deep_link: Optional[str] = None


class FlightDetailDTO(BaseModel):
    id: int
    uuid: str
    flight_number: str
    airline: AirlineDTO
    origin: AirportDTO
    destination: AirportDTO
    departure_time: datetime
    arrival_time: datetime
    duration_minutes: int
    stops: int
    stopover_airports: List[str] = Field(default_factory=list)
    aircraft: Optional[AircraftDTO] = None
    terminal_origin: Optional[str] = None
    terminal_destination: Optional[str] = None
    flight_status: FlightStatusEnum
    fares: List[FareDTO] = Field(default_factory=list)
    data_source: Optional[str] = None

"""
Pydantic v2 schemas for Intracity Metropolitan Bus transit networks & routes.
"""

from typing import List, Optional
from pydantic import BaseModel, ConfigDict


class IntracityCitySummaryDTO(BaseModel):
    id: Optional[int] = None
    city_name: str
    primary_operator: str
    state: str
    total_active_fleet: int
    total_routes_count: int
    electric_buses_count: int
    cng_buses_count: int
    diesel_buses_count: int
    daily_ridership_lakhs: float
    average_fare_min: float = 5.0
    fare_currency: str = "INR"

    model_config = ConfigDict(from_attributes=True)


class IntracityBusRouteDTO(BaseModel):
    id: Optional[int] = None
    city: str
    route_number: str
    operator: str
    origin_terminal: str
    destination_terminal: str
    distance_km: float
    bus_count: int
    bus_type: str
    frequency_minutes: int
    first_bus_time: str
    last_bus_time: str
    fare_min: float
    fare_max: float
    ac_fare_min: Optional[float] = 10.0
    ac_fare_max: Optional[float] = 25.0
    non_ac_fare_min: Optional[float] = 5.0
    non_ac_fare_max: Optional[float] = 15.0
    depot_name: Optional[str] = "Central Regional Depot"
    reverse_direction: Optional[str] = None
    total_daily_trips: Optional[int] = 120
    departure_slots: Optional[str] = None
    major_stops: str
    is_high_frequency: bool = True

    model_config = ConfigDict(from_attributes=True)


class IntracityRouteListResponse(BaseModel):
    items: List[IntracityBusRouteDTO]
    total: int
    page: int
    page_size: int
    city: Optional[str] = None

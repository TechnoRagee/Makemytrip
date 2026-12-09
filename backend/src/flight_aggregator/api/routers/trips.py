"""
Multi-Modal Trip Comparison API router:
Unified search comparing Flights, Trains, and Buses side-by-side with cheapest/fastest badges.
"""

from datetime import date
from typing import Optional
from fastapi import APIRouter, Depends, Query

from flight_aggregator.api.dependencies import get_current_client
from flight_aggregator.schemas.multimodal import MultiModalSearchResponse
from flight_aggregator.services.multimodal_service import MultiModalService

router = APIRouter(tags=["Multi-Modal Trips"])


@router.get(
    "/trips/search",
    response_model=MultiModalSearchResponse,
    summary="Multi-Modal Trip Search & Comparison",
    description="Cross-compare flights, trains, and intercity buses side-by-side between any two Indian cities with cheapest/fastest highlights.",
)
async def search_trips(
    origin: str = Query(..., description="Origin city, airport code (DEL), or station code (NDLS)", examples=["Delhi"]),
    destination: str = Query(..., description="Destination city, airport code (BOM), or station code (MMCT)", examples=["Mumbai"]),
    travel_date: date = Query(..., description="Date of journey YYYY-MM-DD", examples=["2026-10-15"]),
    sort_by: Optional[str] = Query("price", description="Sort criteria: 'price' (cheapest first), 'duration' (fastest first), or 'departure'"),
    client: dict = Depends(get_current_client),
):
    return await MultiModalService.compare_trips(
        origin=origin,
        destination=destination,
        travel_date=travel_date,
        sort_by=sort_by or "price",
    )

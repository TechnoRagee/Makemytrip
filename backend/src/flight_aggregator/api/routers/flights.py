"""
Flight search and flight details API endpoints.
"""

from datetime import date
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from flight_aggregator.core.database import get_db_session
from flight_aggregator.api.dependencies import get_current_client
from flight_aggregator.schemas.request_builder import build_request_model
from flight_aggregator.schemas.search import FlightSearchRequest, FlightSearchResponse
from flight_aggregator.schemas.flight import FlightDetailDTO
from flight_aggregator.schemas.common import CabinClass, SortBy
from flight_aggregator.services.flight_service import FlightService

router = APIRouter(prefix="/flights", tags=["Flights"])


@router.get(
    "/search",
    response_model=FlightSearchResponse,
    summary="Search Flights",
    description="Search real-time and cached flights across routes with filtering and sorting.",
)
async def search_flights(
    origin: str = Query(..., min_length=3, max_length=3, description="Origin 3-letter IATA (e.g. DEL)", examples=["DEL"]),
    destination: str = Query(..., min_length=3, max_length=3, description="Destination 3-letter IATA (e.g. BOM)", examples=["BOM"]),
    departure_date: date = Query(..., description="Departure date YYYY-MM-DD", examples=["2026-10-15"]),
    return_date: Optional[str] = Query(None, description="Optional return date for round-trip"),
    passengers: int = Query(1, ge=1, le=9, description="Number of passengers"),
    cabin_class: CabinClass = Query(CabinClass.ECONOMY, description="Preferred cabin class"),
    max_stops: Optional[str] = Query(None, description="Max stops"),
    airlines: Optional[List[str]] = Query(None, description="Filter by airline code (e.g. 6E, AI)"),
    max_price: Optional[str] = Query(None, description="Max price filter"),
    sort_by: SortBy = Query(SortBy.PRICE_ASC, description="Sort order"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Page size"),
    session: AsyncSession = Depends(get_db_session),
    client: dict = Depends(get_current_client),
):
    # Params stay loosely typed so the frontend's "null"/"undefined" strings are tolerated
    # (sanitized by the model); genuinely invalid values become 422 via build_request_model.
    req = build_request_model(
        FlightSearchRequest,
        origin=origin,
        destination=destination,
        departure_date=departure_date,
        return_date=return_date,
        passengers=passengers,
        cabin_class=cabin_class,
        max_stops=max_stops,
        airlines=airlines,
        max_price=max_price,
        sort_by=sort_by,
        page=page,
        page_size=page_size,
    )
    return await FlightService.search(session, req)


@router.get(
    "/{flight_id}",
    response_model=FlightDetailDTO,
    summary="Get Flight Details",
    description="Retrieve comprehensive details for a specific flight by database ID.",
)
async def get_flight(
    flight_id: int,
    session: AsyncSession = Depends(get_db_session),
    client: dict = Depends(get_current_client),
):
    flight = await FlightService.get_flight_by_id(session, flight_id)
    if not flight:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Flight with ID {flight_id} was not found.",
        )
    return flight

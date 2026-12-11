"""
Railway API endpoints: Train search and Railway Station directory.
"""

from datetime import date
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from flight_aggregator.core.database import get_db_session
from flight_aggregator.api.dependencies import get_current_client
from flight_aggregator.schemas.railway import TrainSearchRequest, TrainSearchResponse
from flight_aggregator.schemas.request_builder import build_request_model
from flight_aggregator.services.train_service import TrainService

router = APIRouter(tags=["Railways"])


@router.get(
    "/trains/search",
    response_model=TrainSearchResponse,
    summary="Search Trains",
    description="Search real-time and scheduled trains between stations or cities with class filters and pricing.",
)
async def search_trains(
    origin: str = Query(..., description="Origin station code (e.g. NDLS) or city name (e.g. Delhi)"),
    destination: str = Query(..., description="Destination station code (e.g. MMCT) or city name (e.g. Mumbai)"),
    travel_date: date = Query(..., description="Travel date YYYY-MM-DD"),
    travel_class: Optional[str] = Query(None, description="Optional class filter: 1A, 2A, 3A, SL, CC, EC"),
    quota: Optional[str] = Query("GN", description="Railway quota (default: GN for General)"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Page size"),
    session: AsyncSession = Depends(get_db_session),
    client: dict = Depends(get_current_client),
):
    req = build_request_model(
        TrainSearchRequest,
        origin=origin,
        destination=destination,
        travel_date=travel_date,
        travel_class=travel_class,
        quota=quota or "GN",
        page=page,
        page_size=page_size,
    )
    return await TrainService.search(session, req)


@router.get(
    "/stations",
    summary="List Railway Stations",
    description="Directory of railway stations with city, state, zone, and search capabilities.",
)
@router.get(
    "/trains/stations",
    summary="List Railway Stations (Alias)",
    include_in_schema=False,
)
async def list_stations(
    query: Optional[str] = Query(None, description="Search by station code, name, or city"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
    client: dict = Depends(get_current_client),
):
    items, total = await TrainService.get_stations(session, query, page, page_size)
    return {"items": items, "total": total, "page": page, "page_size": page_size}

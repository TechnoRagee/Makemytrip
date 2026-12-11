"""
Intercity Bus API endpoints: Bus search and Operator directory.
"""

from datetime import date
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from flight_aggregator.core.database import get_db_session
from flight_aggregator.api.dependencies import get_current_client
from flight_aggregator.schemas.bus import BusSearchRequest, BusSearchResponse
from flight_aggregator.schemas.request_builder import build_request_model
from flight_aggregator.services.bus_service import BusService

router = APIRouter(tags=["Buses"])


@router.get(
    "/buses/search",
    response_model=BusSearchResponse,
    summary="Search Buses",
    description="Search intercity bus services between cities with bus type, operator filters, and boarding points.",
)
async def search_buses(
    origin: str = Query(..., description="Origin city (e.g. Delhi or Mumbai)"),
    destination: str = Query(..., description="Destination city (e.g. Mumbai or Jaipur)"),
    travel_date: date = Query(..., description="Travel date YYYY-MM-DD"),
    bus_type: Optional[str] = Query(None, description="AC_SLEEPER, SEMI_SLEEPER, ELECTRIC_AC"),
    operator: Optional[str] = Query(None, description="Bus operator name"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Page size"),
    session: AsyncSession = Depends(get_db_session),
    client: dict = Depends(get_current_client),
):
    req = build_request_model(
        BusSearchRequest,
        origin=origin,
        destination=destination,
        travel_date=travel_date,
        bus_type=bus_type,
        operator=operator,
        page=page,
        page_size=page_size,
    )
    return await BusService.search(session, req)


@router.get(
    "/bus-operators",
    summary="List Bus Operators",
    description="Directory of registered bus operators, ratings, and fleet details.",
)
@router.get(
    "/buses/operators",
    summary="List Bus Operators (Alias)",
    include_in_schema=False,
)
async def list_operators(
    query: Optional[str] = Query(None, description="Search operator name"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
    client: dict = Depends(get_current_client),
):
    items, total = await BusService.get_operators(session, query, page, page_size)
    return {"items": items, "total": total, "page": page, "page_size": page_size}

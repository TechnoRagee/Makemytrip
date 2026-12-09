"""
Intracity Bus API Router: Metropolitan routes, active bus counts, and transit summaries.
"""

from typing import List, Optional
import os
from pathlib import Path
from fastapi import APIRouter, Depends, Query, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from flight_aggregator.core.database import get_db_session
from flight_aggregator.schemas.intracity_bus import (
    IntracityCitySummaryDTO,
    IntracityBusRouteDTO,
    IntracityRouteListResponse,
)
from flight_aggregator.services.intracity_bus_service import IntracityBusService

router = APIRouter(prefix="/buses/intracity", tags=["Intracity Metropolitan Buses"])


@router.get(
    "/cities",
    response_model=List[IntracityCitySummaryDTO],
    summary="List Metropolitan City Transit Summaries",
    description="Retrieve fleet statistics, electric bus counts, and daily ridership for Delhi, Mumbai, Bengaluru, and Chennai.",
)
async def get_metropolitan_cities(
    session: AsyncSession = Depends(get_db_session),
):
    cities = await IntracityBusService.get_cities(session)
    return cities


@router.get(
    "/routes",
    response_model=IntracityRouteListResponse,
    summary="Search & Filter Intracity Bus Routes",
    description="Query city bus routes by city, operator, propulsion type (Electric/CNG/Diesel), airport express status, and stops.",
)
async def list_intracity_routes(
    city: Optional[str] = Query(None, description="Metropolitan city: Delhi, Mumbai, Bengaluru, or Chennai"),
    operator: Optional[str] = Query(None, description="Operator name: DTC, DIMTS, BEST, BMTC, MTC"),
    bus_type: Optional[str] = Query(None, description="Bus type: Electric AC, CNG Low-Floor, Volvo AC, etc."),
    search: Optional[str] = Query(None, description="Search route number, terminals, or major stops"),
    is_electric: Optional[bool] = Query(None, description="Filter purely electric bus corridors"),
    is_airport: Optional[bool] = Query(None, description="Filter dedicated airport express routes"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=300, description="Items per page"),
    session: AsyncSession = Depends(get_db_session),
):
    routes, total = await IntracityBusService.get_routes(
        session=session,
        city=city,
        operator=operator,
        bus_type=bus_type,
        search=search,
        is_electric=is_electric,
        is_airport=is_airport,
        page=page,
        page_size=page_size,
    )
    return IntracityRouteListResponse(
        items=routes,
        total=total,
        page=page,
        page_size=page_size,
        city=city,
    )


@router.get(
    "/routes/{route_id}",
    response_model=IntracityBusRouteDTO,
    summary="Get Intracity Route by ID",
    description="Retrieve comprehensive telemetry, stops, active buses, and frequency for a specific city bus route.",
)
async def get_route_details(
    route_id: int,
    session: AsyncSession = Depends(get_db_session),
):
    route = await IntracityBusService.get_route_by_id(session, route_id)
    if not route:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Intracity bus route with ID {route_id} not found",
        )
    return route


@router.get(
    "/download/{format}",
    summary="Download Extracted Dataset",
    description="Download the full intracity metropolitan bus dataset as JSON or CSV file.",
)
async def download_dataset(format: str):
    fmt = format.lower()
    if fmt == "json":
        filename = "intracity_buses_metro.json"
        media_type = "application/json"
    elif fmt == "csv":
        filename = "intracity_buses_metro.csv"
        media_type = "text/csv"
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported format. Choose 'json' or 'csv'",
        )

    candidates = [
        Path(__file__).resolve().parents[4] / "data" / filename,
        Path(__file__).resolve().parents[3] / "data" / filename,
        Path.cwd() / "data" / filename,
    ]
    file_path = None
    for p in candidates:
        resolved = p.resolve()
        data_root = p.parent.resolve()
        if resolved.is_relative_to(data_root) and resolved.is_file():
            file_path = resolved
            break

    if not file_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dataset file {filename} has not been generated yet.",
        )

    return FileResponse(
        path=file_path,
        media_type=media_type,
        filename=filename,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )

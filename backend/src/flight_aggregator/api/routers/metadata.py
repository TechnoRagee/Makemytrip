"""
Metadata endpoints: Airlines, Airports, and Routes.
"""

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from flight_aggregator.core.database import get_db_session
from flight_aggregator.api.dependencies import get_current_client
from flight_aggregator.services.metadata_service import MetadataService

router = APIRouter(tags=["Metadata"])


@router.get("/airlines", summary="List Airlines")
async def list_airlines(
    query: Optional[str] = Query(None, description="Search by name or IATA code"),
    is_active: Optional[bool] = Query(None, description="Filter active status"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
    client: dict = Depends(get_current_client),
):
    items, total = await MetadataService.get_airlines(session, query, is_active, page, page_size)
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/airports", summary="List Airports")
async def list_airports(
    query: Optional[str] = Query(None, description="Search by IATA code, city, or name"),
    country: Optional[str] = Query(None, description="Filter by country"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
    client: dict = Depends(get_current_client),
):
    items, total = await MetadataService.get_airports(session, query, country, page, page_size)
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/routes", summary="List Routes")
async def list_routes(
    origin: Optional[str] = Query(None, min_length=3, max_length=3, description="Origin airport IATA"),
    destination: Optional[str] = Query(None, min_length=3, max_length=3, description="Destination airport IATA"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
    client: dict = Depends(get_current_client),
):
    items, total = await MetadataService.get_routes(session, origin, destination, page, page_size)
    return {"items": items, "total": total, "page": page, "page_size": page_size}

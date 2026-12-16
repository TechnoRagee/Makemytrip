"""
Fares, Flight Status, and Search History API endpoints.
"""

from datetime import date
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Query, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from flight_aggregator.core.database import get_db_session
from flight_aggregator.api.dependencies import get_current_client, require_admin_role
from flight_aggregator.services.metadata_service import MetadataService
from flight_aggregator.services.transit_status_service import LIVE_UNAVAILABLE, NOT_FOUND, TransitStatusService

router = APIRouter(tags=["Fares & Status"])


@router.get("/fares", summary="Get Historical Fare Records")
async def get_fares(
    flight_number: str = Query(..., description="Flight number (e.g. 6E-204)"),
    cabin_class: Optional[str] = Query(None, description="ECONOMY, BUSINESS, etc."),
    session: AsyncSession = Depends(get_db_session),
    client: dict = Depends(get_current_client),
):
    fares = await MetadataService.get_fare_history(session, flight_number, cabin_class)
    return {"flight_number": flight_number, "history": fares}


@router.get("/flight-status", summary="Get Scheduled Flight Times (live status unavailable)")
async def get_flight_status(
    flight_number: str = Query(..., description="Flight number (e.g. 6E-204)"),
    date: Optional[date] = Query(None, description="Departure date"),
    session: AsyncSession = Depends(get_db_session),
    client: dict = Depends(get_current_client),
):
    results = await MetadataService.get_flight_status(session, flight_number, date)
    return {
        "flight_number": flight_number,
        "live_available": False,
        "message": LIVE_UNAVAILABLE if results else NOT_FOUND,
        "results": results,
    }


@router.get("/transit-status", summary="Look Up a Service's Timetable (live status unavailable)")
async def get_transit_status(
    query: str = Query(..., max_length=80, description="Service identifier: Flight, Train number, or Bus route"),
    mode: Optional[str] = Query("auto", description="auto, flight, train, citybus, intercity"),
    client: dict = Depends(get_current_client),
):
    return await run_in_threadpool(TransitStatusService.get_status, query, mode or "auto")


@router.get("/search-history", summary="Get Search History Audit Log")
async def get_search_history(
    origin: Optional[str] = Query(None, min_length=3, max_length=3),
    destination: Optional[str] = Query(None, min_length=3, max_length=3),
    limit: int = Query(50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
    admin_user: dict = Depends(require_admin_role("superadmin", "admin")),
):
    history = await MetadataService.get_search_history(session, origin, destination, limit)
    return {"history": history, "count": len(history)}

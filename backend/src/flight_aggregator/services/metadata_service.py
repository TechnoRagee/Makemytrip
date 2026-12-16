"""
Metadata Service: lookup endpoints for Airlines, Airports, Routes, Fares, Status and Search History.
"""

from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import select, and_, or_, desc, func
from sqlalchemy.orm import aliased, selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from flight_aggregator.models.aviation import Airline, Airport, Route
from flight_aggregator.models.flight import Flight
from flight_aggregator.models.fare import FlightFare, FareClass
from flight_aggregator.models.search import SearchResult, CollectionRun
from flight_aggregator.core.security import escape_like_wildcards


class MetadataService:
    @staticmethod
    async def get_airlines(
        session: AsyncSession,
        query: Optional[str] = None,
        is_active: Optional[bool] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Tuple[List[Dict[str, Any]], int]:
        stmt = select(Airline)
        if query:
            q = f"%{escape_like_wildcards(query.upper())}%"
            stmt = stmt.where(or_(Airline.iata_code.ilike(q, escape="!"), Airline.name.ilike(q, escape="!")))
        if is_active is not None:
            stmt = stmt.where(Airline.is_active == is_active)

        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = (await session.execute(count_stmt)).scalar() or 0

        stmt = stmt.offset((page - 1) * page_size).limit(page_size).order_by(Airline.name)
        res = await session.execute(stmt)
        items = [
            {
                "id": a.id,
                "iata_code": a.iata_code,
                "icao_code": a.icao_code,
                "name": a.name,
                "country": a.country,
                "logo_url": a.logo_url,
                "is_active": a.is_active,
            }
            for a in res.scalars().all()
        ]
        return items, total

    @staticmethod
    async def get_airports(
        session: AsyncSession,
        query: Optional[str] = None,
        country: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Tuple[List[Dict[str, Any]], int]:
        stmt = select(Airport)
        if query:
            q = f"%{escape_like_wildcards(query)}%"
            stmt = stmt.where(
                or_(
                    Airport.iata_code.ilike(q, escape="!"),
                    Airport.city.ilike(q, escape="!"),
                    Airport.name.ilike(q, escape="!"),
                    Airport.country.ilike(q, escape="!"),
                )
            )
        if country:
            stmt = stmt.where(Airport.country.ilike(f"%{escape_like_wildcards(country)}%", escape="!"))

        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = (await session.execute(count_stmt)).scalar() or 0

        stmt = stmt.offset((page - 1) * page_size).limit(page_size).order_by(Airport.city)
        res = await session.execute(stmt)
        items = [
            {
                "id": a.id,
                "iata_code": a.iata_code,
                "icao_code": a.icao_code,
                "name": a.name,
                "city": a.city,
                "country": a.country,
                "timezone": a.timezone,
            }
            for a in res.scalars().all()
        ]
        return items, total

    @staticmethod
    async def get_routes(
        session: AsyncSession,
        origin: Optional[str] = None,
        destination: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Tuple[List[Dict[str, Any]], int]:
        stmt = select(Route).options(
            selectinload(Route.origin_airport),
            selectinload(Route.destination_airport),
        )
        # Separate aliases: joining `airports` twice unaliased fails on MySQL
        # (1066 Not unique table/alias) when both filters are supplied.
        if origin:
            orig_airport = aliased(Airport, name="orig_airport")
            stmt = stmt.join(orig_airport, Route.origin_airport_id == orig_airport.id).where(
                orig_airport.iata_code == origin.upper()
            )
        if destination:
            dest_airport = aliased(Airport, name="dest_airport")
            stmt = stmt.join(dest_airport, Route.destination_airport_id == dest_airport.id).where(
                dest_airport.iata_code == destination.upper()
            )

        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = (await session.execute(count_stmt)).scalar() or 0

        stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        res = await session.execute(stmt)
        items = [
            {
                "id": r.id,
                "origin": r.origin_airport.iata_code,
                "origin_city": r.origin_airport.city,
                "destination": r.destination_airport.iata_code,
                "destination_city": r.destination_airport.city,
                "distance_km": r.distance_km,
            }
            for r in res.scalars().all()
        ]
        return items, total

    @staticmethod
    async def get_flight_status(
        session: AsyncSession,
        flight_number: str,
        departure_date: Optional[date] = None,
    ) -> List[Dict[str, Any]]:
        stmt = (
            select(Flight)
            .options(
                selectinload(Flight.airline),
                selectinload(Flight.route).selectinload(Route.origin_airport),
                selectinload(Flight.route).selectinload(Route.destination_airport),
            )
            .where(Flight.flight_number == flight_number.upper().strip())
            .order_by(Flight.departure_time)
        )
        if departure_date:
            start = datetime.combine(departure_date, time.min)
            stmt = stmt.where(Flight.departure_time >= start, Flight.departure_time < start + timedelta(days=1))
        res = await session.execute(stmt)
        flights = res.scalars().all()
        results = []
        for f in flights:
            results.append({
                "flight_number": f.flight_number,
                "airline": f.airline.name,
                "origin": f.route.origin_airport.iata_code,
                "destination": f.route.destination_airport.iata_code,
                "scheduled_departure": f.departure_time.isoformat(),
                "scheduled_arrival": f.arrival_time.isoformat(),
                # No live source is connected: nothing is known about delay, gate or progress
                "status": "UNAVAILABLE",
                "delay_minutes": None,
                "terminal_origin": f.terminal_origin,
                "terminal_destination": f.terminal_destination,
                "gate": None,
            })
        return results

    @staticmethod
    async def get_fare_history(
        session: AsyncSession,
        flight_number: str,
        cabin_class: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        stmt = (
            select(FlightFare)
            .join(FlightFare.flight)
            .join(FlightFare.fare_class)
            .options(selectinload(FlightFare.fare_class))
            .where(Flight.flight_number == flight_number.upper().strip())
            .order_by(desc(FlightFare.recorded_at))
        )
        if cabin_class:
            stmt = stmt.where(FareClass.cabin_class == cabin_class.upper())

        res = await session.execute(stmt)
        fares = res.scalars().all()
        return [
            {
                "id": f.id,
                "fare_class": f.fare_class.name if f.fare_class else "Standard",
                "cabin_class": f.fare_class.cabin_class if f.fare_class else "ECONOMY",
                "base_fare": float(f.base_fare),
                "taxes": float(f.taxes),
                "total_fare": float(f.total_fare),
                "currency": f.currency,
                "is_current": f.is_current,
                "recorded_at": f.recorded_at.isoformat(),
            }
            for f in fares
        ]

    @staticmethod
    async def get_search_history(
        session: AsyncSession,
        origin: Optional[str] = None,
        destination: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        stmt = select(SearchResult).order_by(desc(SearchResult.created_at)).limit(limit)
        if origin:
            stmt = stmt.where(SearchResult.origin == origin.upper())
        if destination:
            stmt = stmt.where(SearchResult.destination == destination.upper())

        res = await session.execute(stmt)
        records = res.scalars().all()
        return [
            {
                "id": r.id,
                "search_hash": r.search_hash,
                "origin": r.origin,
                "destination": r.destination,
                "departure_date": str(r.departure_date),
                "cabin_class": r.cabin_class,
                "created_at": r.created_at.isoformat(),
            }
            for r in records
        ]

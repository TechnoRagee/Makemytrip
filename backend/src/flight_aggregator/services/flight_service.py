"""
Flight Service: coordinates caching, worker dispatching, DB queries, filtering and sorting.
"""

import math
import time
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Tuple
from sqlalchemy import select, and_, or_, desc, asc
from sqlalchemy.orm import selectinload, aliased
from sqlalchemy.ext.asyncio import AsyncSession

from flight_aggregator.core.config import settings
from flight_aggregator.core.logging import logger
from flight_aggregator.cache import get_cache
from flight_aggregator.workers import get_job_queue
from flight_aggregator.models.aviation import Airline, Airport, Route, Aircraft
from flight_aggregator.models.flight import Flight, FlightStatus
from flight_aggregator.models.fare import FareClass, FlightFare
from flight_aggregator.schemas.search import (
    FlightSearchRequest,
    FlightSearchResponse,
    SearchMetadata,
)
from flight_aggregator.schemas.flight import (
    FlightDetailDTO,
    AirlineDTO,
    AirportDTO,
    AircraftDTO,
    FareDTO,
)
from flight_aggregator.schemas.common import CabinClass, FlightStatusEnum, CurrencyEnum, SortBy


class FlightService:
    @staticmethod
    def _model_to_dto(flight: Flight, fares: List[FlightFare]) -> FlightDetailDTO:
        fare_dtos = [
            FareDTO(
                id=f.id,
                fare_class_code=f.fare_class.code if f.fare_class else "SAVER",
                cabin_class=CabinClass(f.fare_class.cabin_class) if f.fare_class else CabinClass.ECONOMY,
                name=f.fare_class.name if f.fare_class else "Standard",
                base_fare=float(f.base_fare),
                taxes=float(f.taxes),
                total_fare=float(f.total_fare),
                currency=CurrencyEnum(f.currency),
                baggage_cabin=f.fare_class.baggage_cabin if f.fare_class else "7 kg",
                baggage_checkin=f.fare_class.baggage_checkin if f.fare_class else "15 kg",
                is_refundable=f.fare_class.is_refundable if f.fare_class else False,
                seats_available=f.seats_available,
                booking_deep_link=f.booking_deep_link,
            )
            for f in fares
        ]

        # Stopovers
        stopovers = [s.strip() for s in flight.stopover_airports.split(",")] if flight.stopover_airports else []

        return FlightDetailDTO(
            id=flight.id,
            uuid=flight.uuid,
            flight_number=flight.flight_number,
            airline=AirlineDTO(
                iata_code=flight.airline.iata_code,
                name=flight.airline.name,
                logo_url=flight.airline.logo_url,
                country=flight.airline.country,
            ),
            origin=AirportDTO(
                iata_code=flight.route.origin_airport.iata_code,
                name=flight.route.origin_airport.name,
                city=flight.route.origin_airport.city,
                country=flight.route.origin_airport.country,
                timezone=flight.route.origin_airport.timezone,
            ),
            destination=AirportDTO(
                iata_code=flight.route.destination_airport.iata_code,
                name=flight.route.destination_airport.name,
                city=flight.route.destination_airport.city,
                country=flight.route.destination_airport.country,
                timezone=flight.route.destination_airport.timezone,
            ),
            departure_time=flight.departure_time,
            arrival_time=flight.arrival_time,
            duration_minutes=flight.duration_minutes,
            stops=flight.stops,
            stopover_airports=stopovers,
            aircraft=AircraftDTO(
                model=flight.aircraft.model,
                manufacturer=flight.aircraft.manufacturer,
                code=flight.aircraft.code,
            ) if flight.aircraft else None,
            terminal_origin=flight.terminal_origin,
            terminal_destination=flight.terminal_destination,
            flight_status=FlightStatusEnum(flight.flight_status) if flight.flight_status in FlightStatusEnum._value2member_map_ else FlightStatusEnum.SCHEDULED,
            fares=fare_dtos,
            data_source=flight.data_source.name if flight.data_source else "Aggregator",
        )

    @classmethod
    async def _query_database_flights(
        cls, session: AsyncSession, request: FlightSearchRequest
    ) -> List[FlightDetailDTO]:
        # Build query for origin & destination across the target departure date
        start_of_day = datetime(request.departure_date.year, request.departure_date.month, request.departure_date.day, 0, 0, 0)
        end_of_day = start_of_day + timedelta(days=1)

        OriginAirport = aliased(Airport, name="origin_ap")
        DestAirport = aliased(Airport, name="dest_ap")

        stmt = (
            select(Flight)
            .join(Flight.route)
            .join(OriginAirport, Route.origin_airport_id == OriginAirport.id)
            .join(DestAirport, Route.destination_airport_id == DestAirport.id)
            .join(Flight.airline)
            .options(
                selectinload(Flight.airline),
                selectinload(Flight.route).selectinload(Route.origin_airport),
                selectinload(Flight.route).selectinload(Route.destination_airport),
                selectinload(Flight.aircraft),
                selectinload(Flight.data_source),
                selectinload(Flight.fares).selectinload(FlightFare.fare_class),
            )
            .where(
                and_(
                    OriginAirport.iata_code == request.origin,
                    DestAirport.iata_code == request.destination,
                    Flight.departure_time >= start_of_day,
                    Flight.departure_time < end_of_day,
                )
            )
        )

        # Filters
        if request.max_stops is not None:
            stmt = stmt.where(Flight.stops <= request.max_stops)
        if request.airlines:
            stmt = stmt.where(Airline.iata_code.in_([a.upper() for a in request.airlines]))

        res = await session.execute(stmt)
        flights = res.scalars().all()

        dtos: List[FlightDetailDTO] = []
        for f in flights:
            current_fares = [fare for fare in f.fares if fare.is_current]
            if not current_fares:
                current_fares = f.fares
            # Filter fares by cabin class
            filtered_fares = [
                fare for fare in current_fares
                if not fare.fare_class or fare.fare_class.cabin_class == request.cabin_class.value
            ]
            if not filtered_fares and current_fares:
                filtered_fares = current_fares
            if request.max_price:
                filtered_fares = [fare for fare in filtered_fares if float(fare.total_fare) <= request.max_price]

            if filtered_fares:
                dtos.append(cls._model_to_dto(f, filtered_fares))
            elif not f.fares:
                # Provide standard estimated fare DTO for 365-day expanded schedule instances
                dist = float(f.route.distance_km or 900.0) if f.route else 900.0
                base = round(max(1850.0, dist * 4.15), 2)
                if request.cabin_class == CabinClass.BUSINESS:
                    base = round(base * 2.4, 2)
                elif request.cabin_class == CabinClass.PREMIUM_ECONOMY:
                    base = round(base * 1.45, 2)
                taxes = round(base * 0.12, 2)
                total_fare = round(base + taxes, 2)
                if not request.max_price or total_fare <= request.max_price:
                    dto = cls._model_to_dto(f, [])
                    dto.fares = [
                        FareDTO(
                            id=f.id,
                            fare_class_code="SAVER",
                            cabin_class=request.cabin_class,
                            name=f"{request.cabin_class.value.title()} Standard",
                            base_fare=base,
                            taxes=taxes,
                            total_fare=total_fare,
                            currency=CurrencyEnum.INR,
                            baggage_cabin="7 kg",
                            baggage_checkin="15 kg",
                            is_refundable=False,
                            seats_available=9,
                            booking_deep_link=None,
                        )
                    ]
                    dtos.append(dto)

        # Sorting
        if request.sort_by == SortBy.PRICE_ASC:
            dtos.sort(key=lambda x: min([f.total_fare for f in x.fares]) if x.fares else float("inf"))
        elif request.sort_by == SortBy.PRICE_DESC:
            dtos.sort(key=lambda x: min([f.total_fare for f in x.fares]) if x.fares else 0, reverse=True)
        elif request.sort_by == SortBy.DURATION_ASC:
            dtos.sort(key=lambda x: x.duration_minutes)
        elif request.sort_by == SortBy.DEPARTURE_ASC:
            dtos.sort(key=lambda x: x.departure_time)

        return dtos

    @classmethod
    async def search(cls, session: AsyncSession, request: FlightSearchRequest) -> FlightSearchResponse:
        start_time = time.time()
        cache = await get_cache()
        cache_key = (
            f"flight_search:{request.search_hash}:{request.filter_hash}:"
            f"{request.sort_by.value}:{request.page}:{request.page_size}"
        )

        # 1. Check Cache
        cached_data = await cache.get(cache_key)
        if cached_data:
            logger.info(f"Cache HIT for query {request.origin}->{request.destination}")
            resp = FlightSearchResponse.model_validate(cached_data)
            resp.metadata.cached = True
            resp.metadata.execution_time_ms = int((time.time() - start_time) * 1000)
            return resp

        # 2. Check Database
        db_flights = await cls._query_database_flights(session, request)

        # 3. If missing/empty, trigger worker collection job. All collection sources are
        #    mock-backed, so this only runs when synthetic data is explicitly enabled.
        if not db_flights and not settings.MOCK_DATA_ENABLED:
            logger.info(f"No stored flights for {request.origin}->{request.destination}; mock collection disabled.")
        if not db_flights and settings.MOCK_DATA_ENABLED:
            logger.info(f"No records found in DB for {request.origin}->{request.destination}. Dispatching collection worker...")
            queue = get_job_queue()
            job_id = await queue.enqueue_search(request, source_name=settings.DEFAULT_SOURCE)
            # Wait for completion up to configured timeout
            await queue.wait_for_completion(job_id, timeout_seconds=float(settings.COLLECTION_TIMEOUT_SECONDS))
            # Refresh session snapshot to see rows committed by worker
            session.expire_all()
            await session.commit()
            # Query again
            db_flights = await cls._query_database_flights(session, request)

        # 4. Paginate
        total_results = len(db_flights)
        start_idx = (request.page - 1) * request.page_size
        end_idx = start_idx + request.page_size
        paginated_flights = db_flights[start_idx:end_idx]
        total_pages = math.ceil(total_results / request.page_size) if total_results > 0 else 1

        exec_time = int((time.time() - start_time) * 1000)
        metadata = SearchMetadata(
            search_hash=request.search_hash,
            total_results=total_results,
            page=request.page,
            page_size=request.page_size,
            total_pages=total_pages,
            cached=False,
            source_confidence=1.0,
            execution_time_ms=exec_time,
            timestamp=datetime.now(timezone.utc),
        )
        response = FlightSearchResponse(metadata=metadata, flights=paginated_flights)

        # 5. Populate Cache
        await cache.set(cache_key, response.model_dump(mode="json"), ttl_seconds=settings.CACHE_TTL_SECONDS)

        return response

    @classmethod
    async def get_flight_by_id(cls, session: AsyncSession, flight_id: int) -> Optional[FlightDetailDTO]:
        stmt = (
            select(Flight)
            .options(
                selectinload(Flight.airline),
                selectinload(Flight.route).selectinload(Route.origin_airport),
                selectinload(Flight.route).selectinload(Route.destination_airport),
                selectinload(Flight.aircraft),
                selectinload(Flight.data_source),
                selectinload(Flight.fares).selectinload(FlightFare.fare_class),
            )
            .where(Flight.id == flight_id)
        )
        res = await session.execute(stmt)
        flight = res.scalar_one_or_none()
        if not flight:
            return None
        return cls._model_to_dto(flight, flight.fares)

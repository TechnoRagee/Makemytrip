"""
Bus Service: handles bus searches, caching, operator lookups, and DB queries.
"""

from datetime import datetime, timedelta, date
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import select, and_, or_, func
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from flight_aggregator.core.database import AsyncSessionFactory
from flight_aggregator.core.config import settings
from flight_aggregator.core.logging import logger
from flight_aggregator.core.security import escape_like_wildcards
from flight_aggregator.cache import get_cache
from flight_aggregator.models.bus import BusOperator, BusService as BusServiceModel, BusBoardingPoint, BusFare
from flight_aggregator.models.search import DataSource, CollectionRun
from flight_aggregator.schemas.bus import (
    BusSearchRequest,
    BusSearchResponse,
    BusItemDTO,
    BusOperatorDTO,
    BoardingPointDTO,
    BusFareDTO,
)
from flight_aggregator.sources.mock_bus_source import MockBusSource
from flight_aggregator.pipeline.bus_storage import BusStorage
from flight_aggregator.services.location_resolver import SmartLocationResolver


class BusService:
    @staticmethod
    def _model_to_dto(srv: BusServiceModel, fares: List[BusFare]) -> BusItemDTO:
        fare_dtos = [
            BusFareDTO(
                id=f.id,
                fare_type=f.fare_type,
                base_fare=float(f.base_fare),
                total_fare=float(f.total_fare),
                currency=f.currency,
                seats_available=f.seats_available,
                window_seats_available=f.window_seats_available,
            )
            for f in fares
        ]

        boarding_pts = [
            BoardingPointDTO(
                name=bp.name,
                landmark=bp.landmark,
                time=bp.scheduled_time,
            )
            for bp in srv.boarding_points
            if bp.point_type == "BOARDING"
        ]

        dropping_pts = [
            BoardingPointDTO(
                name=bp.name,
                landmark=bp.landmark,
                time=bp.scheduled_time,
            )
            for bp in srv.boarding_points
            if bp.point_type == "DROPPING"
        ]

        amenities_list = [a.strip() for a in srv.amenities.split(",")] if srv.amenities else []

        return BusItemDTO(
            id=srv.id,
            service_number=srv.service_number,
            operator=BusOperatorDTO(
                name=srv.operator.name,
                rating=float(srv.operator.rating),
                logo_url=srv.operator.logo_url,
            ),
            origin_city=srv.origin_city,
            destination_city=srv.destination_city,
            bus_type=srv.bus_type,
            departure_time=srv.departure_time,
            arrival_time=srv.arrival_time,
            duration_minutes=srv.duration_minutes,
            amenities=amenities_list,
            live_tracking_enabled=srv.live_tracking_enabled,
            boarding_points=boarding_pts,
            dropping_points=dropping_pts,
            fares=fare_dtos,
        )

    @classmethod
    async def _query_database(
        cls,
        session: AsyncSession,
        origin_city: str,
        destination_city: str,
        travel_date: date,
        bus_type: Optional[str] = None,
        operator: Optional[str] = None,
    ) -> List[BusItemDTO]:
        start_of_day = datetime(travel_date.year, travel_date.month, travel_date.day, 0, 0, 0)
        end_of_day = start_of_day + timedelta(days=1)

        stmt = (
            select(BusServiceModel)
            .join(BusServiceModel.operator)
            .options(
                selectinload(BusServiceModel.operator),
                selectinload(BusServiceModel.boarding_points),
                selectinload(BusServiceModel.fares),
            )
            .where(
                and_(
                    func.lower(BusServiceModel.origin_city) == origin_city.lower(),
                    func.lower(BusServiceModel.destination_city) == destination_city.lower(),
                    BusServiceModel.departure_time >= start_of_day,
                    BusServiceModel.departure_time < end_of_day,
                )
            )
        )

        if bus_type:
            stmt = stmt.where(BusServiceModel.bus_type == bus_type.upper())
        if operator:
            stmt = stmt.where(BusOperator.name.ilike(f"%{escape_like_wildcards(operator)}%", escape="!"))

        res = await session.execute(stmt)
        services = res.scalars().all()

        dtos = []
        for s in services:
            fares = [f for f in s.fares if f.is_current]
            if fares:
                dtos.append(cls._model_to_dto(s, fares))

        return dtos

    @classmethod
    async def search(cls, session: AsyncSession, request: BusSearchRequest) -> BusSearchResponse:
        # Resolve cities from airport/station/city names
        orig_resolved = SmartLocationResolver.resolve(request.origin)
        dest_resolved = SmartLocationResolver.resolve(request.destination)
        origin_city = orig_resolved.city
        destination_city = dest_resolved.city

        cache = await get_cache()
        cache_key = f"bus_search:{origin_city}:{destination_city}:{request.travel_date}:{request.bus_type}:{request.operator}:{request.page}:{request.page_size}"

        cached = await cache.get(cache_key)
        if cached:
            return BusSearchResponse.model_validate(cached)

        # 1. Check DB
        buses = await cls._query_database(
            session,
            origin_city,
            destination_city,
            request.travel_date,
            request.bus_type,
            request.operator,
        )

        # 2. If empty, collect via the mock source - only when synthetic data is enabled.
        if not buses and settings.MOCK_DATA_ENABLED:
            logger.info(f"No bus records found for {origin_city}->{destination_city}. Dispatching MockBusSource...")
            mock_source = MockBusSource()
            collect_req = BusSearchRequest(
                origin=origin_city,
                destination=destination_city,
                travel_date=request.travel_date,
                bus_type=request.bus_type,
                operator=request.operator,
            )
            raw_records = await mock_source.collect(collect_req)

            async with AsyncSessionFactory() as worker_session:
                ds_stmt = select(DataSource).where(DataSource.name == mock_source.name)
                ds = (await worker_session.execute(ds_stmt)).scalar_one_or_none()
                if not ds:
                    ds = DataSource(name=mock_source.name, source_type="MOCK")
                    worker_session.add(ds)
                    await worker_session.flush()

                run = CollectionRun(
                    data_source_id=ds.id,
                    search_hash=f"{origin_city}:{destination_city}:{request.travel_date}",
                    status="RUNNING",
                )
                worker_session.add(run)
                await worker_session.flush()

                await BusStorage.process_and_store(
                    session=worker_session,
                    records=raw_records,
                    search_hash=f"{origin_city}:{destination_city}:{request.travel_date}",
                    collection_run_id=run.id,
                )
                run.status = "COMPLETED"
                run.records_collected = len(raw_records)
                await worker_session.commit()

            # Refresh session to see newly committed rows
            session.expire_all()
            await session.commit()
            buses = await cls._query_database(
                session,
                origin_city,
                destination_city,
                request.travel_date,
                request.bus_type,
                request.operator,
            )

        total_buses = len(buses)
        start_idx = (request.page - 1) * request.page_size
        end_idx = start_idx + request.page_size
        paginated = buses[start_idx:end_idx]

        resp = BusSearchResponse(
            total_buses=total_buses,
            page=request.page,
            page_size=request.page_size,
            travel_date=request.travel_date,
            buses=paginated,
        )

        await cache.set(cache_key, resp.model_dump(mode="json"), ttl_seconds=900)
        return resp

    @staticmethod
    async def get_operators(
        session: AsyncSession,
        query: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Tuple[List[Dict[str, Any]], int]:
        stmt = select(BusOperator)
        if query:
            q = f"%{escape_like_wildcards(query)}%"
            stmt = stmt.where(BusOperator.name.ilike(q, escape="!"))

        total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0
        stmt = stmt.offset((page - 1) * page_size).limit(page_size).order_by(BusOperator.name)
        res = await session.execute(stmt)
        items = [
            {
                "id": op.id,
                "name": op.name,
                "rating": op.rating,
                "logo_url": op.logo_url,
                "is_active": op.is_active,
            }
            for op in res.scalars().all()
        ]
        return items, total

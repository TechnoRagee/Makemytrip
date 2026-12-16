"""
Train Service: manages train searches, caching, station lookups, and DB queries.
"""

from datetime import datetime, timedelta, timezone, date
import math
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import select, and_, or_, func
from sqlalchemy.orm import selectinload, aliased
from sqlalchemy.ext.asyncio import AsyncSession

from flight_aggregator.core.database import AsyncSessionFactory
from flight_aggregator.core.config import settings
from flight_aggregator.core.logging import logger
from flight_aggregator.core.security import escape_like_wildcards
from flight_aggregator.cache import get_cache
from flight_aggregator.models.railway import RailwayStation, Train, TrainSchedule, TrainFare
from flight_aggregator.models.search import DataSource, CollectionRun
from flight_aggregator.schemas.railway import (
    TrainSearchRequest,
    TrainSearchResponse,
    TrainItemDTO,
    TrainFareDTO,
    StationDTO,
)
from flight_aggregator.sources.mock_railway_source import MockRailwaySource
from flight_aggregator.pipeline.railway_storage import RailwayStorage
from flight_aggregator.services.location_resolver import SmartLocationResolver


class TrainService:
    @classmethod
    def _model_to_dto(cls, sched: TrainSchedule, fares: List[TrainFare]) -> TrainItemDTO:
        # Fares exactly as published, each with its own quota. Nothing is derived for another quota: the
        # pages show "Fare unavailable" for a quota that has no published fare.
        fare_dtos = [
            TrainFareDTO(
                id=f.id,
                travel_class=f.travel_class,
                quota=f.quota,
                base_fare=float(f.base_fare),
                total_fare=float(f.total_fare),
                currency=f.currency,
                availability_status=f.availability_status,
            )
            for f in fares
        ]

        return TrainItemDTO(
            id=sched.id,
            train_number=sched.train.train_number,
            name=sched.train.name,
            train_type=sched.train.train_type,
            origin=StationDTO(
                station_code=sched.origin_station.station_code,
                name=sched.origin_station.name,
                city=sched.origin_station.city,
                state=sched.origin_station.state,
            ),
            destination=StationDTO(
                station_code=sched.destination_station.station_code,
                name=sched.destination_station.name,
                city=sched.destination_station.city,
                state=sched.destination_station.state,
            ),
            departure_time=sched.departure_time,
            arrival_time=sched.arrival_time,
            duration_minutes=sched.duration_minutes,
            distance_km=sched.distance_km,
            stops_count=sched.stops_count,
            fares=fare_dtos,
        )

    @classmethod
    async def _query_database(cls, session: AsyncSession, origin_code: str, dest_code: str, travel_date: date, travel_class: Optional[str]) -> List[TrainItemDTO]:
        start_of_day = datetime(travel_date.year, travel_date.month, travel_date.day, 0, 0, 0)
        end_of_day = start_of_day + timedelta(days=1)

        OrigStation = aliased(RailwayStation, name="orig_st")
        DestStation = aliased(RailwayStation, name="dest_st")

        stmt = (
            select(TrainSchedule)
            .join(TrainSchedule.train)
            .join(OrigStation, TrainSchedule.origin_station_id == OrigStation.id)
            .join(DestStation, TrainSchedule.destination_station_id == DestStation.id)
            .options(
                selectinload(TrainSchedule.train),
                selectinload(TrainSchedule.origin_station),
                selectinload(TrainSchedule.destination_station),
                selectinload(TrainSchedule.fares),
            )
            .where(
                and_(
                    OrigStation.station_code == origin_code,
                    DestStation.station_code == dest_code,
                    TrainSchedule.departure_time >= start_of_day,
                    TrainSchedule.departure_time < end_of_day,
                )
            )
        )

        res = await session.execute(stmt)
        schedules = res.scalars().all()

        dtos = []
        for s in schedules:
            fares = [f for f in s.fares if f.is_current]
            if travel_class:
                fares = [f for f in fares if f.travel_class == travel_class.upper()]
            if fares:
                dtos.append(cls._model_to_dto(s, fares))

        return dtos

    @classmethod
    async def search(cls, session: AsyncSession, request: TrainSearchRequest) -> TrainSearchResponse:
        # Resolve stations from city names or station codes
        orig_resolved = SmartLocationResolver.resolve(request.origin)
        dest_resolved = SmartLocationResolver.resolve(request.destination)
        orig_code = orig_resolved.station_code
        dest_code = dest_resolved.station_code

        cache = await get_cache()
        cache_key = f"train_search:{orig_code}:{dest_code}:{request.travel_date}:{request.travel_class}:{request.quota}:{request.page}:{request.page_size}"

        cached = await cache.get(cache_key)
        if cached:
            return TrainSearchResponse.model_validate(cached)

        # 1. Check DB
        trains = await cls._query_database(session, orig_code, dest_code, request.travel_date, request.travel_class)

        # 2. If empty, collect via the mock source - only when synthetic data is enabled.
        if not trains and settings.MOCK_DATA_ENABLED:
            logger.info(f"No train records found for {orig_code}->{dest_code}. Dispatching MockRailwaySource...")
            mock_source = MockRailwaySource()
            # Ensure request uses resolved codes
            collect_req = TrainSearchRequest(
                origin=orig_code,
                destination=dest_code,
                travel_date=request.travel_date,
                travel_class=request.travel_class,
                quota=request.quota,
            )
            raw_records = await mock_source.collect(collect_req)

            async with AsyncSessionFactory() as worker_session:
                # Get or create DataSource
                ds_stmt = select(DataSource).where(DataSource.name == mock_source.name)
                ds = (await worker_session.execute(ds_stmt)).scalar_one_or_none()
                if not ds:
                    ds = DataSource(name=mock_source.name, source_type="MOCK")
                    worker_session.add(ds)
                    await worker_session.flush()

                run = CollectionRun(data_source_id=ds.id, search_hash=f"{orig_code}:{dest_code}:{request.travel_date}", status="RUNNING")
                worker_session.add(run)
                await worker_session.flush()

                await RailwayStorage.process_and_store(
                    session=worker_session,
                    records=raw_records,
                    search_hash=f"{orig_code}:{dest_code}:{request.travel_date}",
                    collection_run_id=run.id,
                )
                run.status = "COMPLETED"
                run.records_collected = len(raw_records)
                await worker_session.commit()

            # Refresh session to see newly committed rows
            session.expire_all()
            await session.commit()
            trains = await cls._query_database(session, orig_code, dest_code, request.travel_date, request.travel_class)

        total_trains = len(trains)
        start_idx = (request.page - 1) * request.page_size
        end_idx = start_idx + request.page_size
        paginated = trains[start_idx:end_idx]

        resp = TrainSearchResponse(
            total_trains=total_trains,
            page=request.page,
            page_size=request.page_size,
            travel_date=request.travel_date,
            trains=paginated,
        )

        await cache.set(cache_key, resp.model_dump(mode="json"), ttl_seconds=900)
        return resp

    @staticmethod
    async def get_stations(session: AsyncSession, query: Optional[str] = None, page: int = 1, page_size: int = 50) -> Tuple[List[Dict[str, Any]], int]:
        stmt = select(RailwayStation)
        if query:
            q = f"%{escape_like_wildcards(query)}%"
            stmt = stmt.where(
                or_(
                    RailwayStation.station_code.ilike(q, escape="!"),
                    RailwayStation.name.ilike(q, escape="!"),
                    RailwayStation.city.ilike(q, escape="!"),
                )
            )

        total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0
        stmt = stmt.offset((page - 1) * page_size).limit(page_size).order_by(RailwayStation.city)
        res = await session.execute(stmt)
        items = [
            {
                "id": s.id,
                "station_code": s.station_code,
                "name": s.name,
                "city": s.city,
                "state": s.state,
                "zone": s.zone,
            }
            for s in res.scalars().all()
        ]
        return items, total

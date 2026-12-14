"""
Bus Storage Pipeline: ingests, archives raw payload, and stores normalized bus entities.
"""

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, List
from sqlalchemy import select, and_, update
from sqlalchemy.ext.asyncio import AsyncSession

from flight_aggregator.core.logging import logger
from flight_aggregator.models.bus import BusOperator, BusService, BusBoardingPoint, BusFare
from flight_aggregator.models.search import DataSource, CollectionRun, RawDataArchive
from flight_aggregator.pipeline.normalizer import normalize_datetime_to_ist_naive


class BusStorage:
    @staticmethod
    async def process_and_store(
        session: AsyncSession,
        records: List[Dict[str, Any]],
        search_hash: str,
        collection_run_id: int,
    ) -> int:
        # Step 1: Raw archive
        raw_str = json.dumps(records)
        checksum = hashlib.sha256(raw_str.encode("utf-8")).hexdigest()
        archive = RawDataArchive(
            collection_run_id=collection_run_id,
            search_hash=search_hash,
            source_name="MMT_BUS_MOCK_SOURCE",
            raw_payload=raw_str,
            checksum=checksum,
        )
        session.add(archive)
        await session.flush()

        persisted = 0
        operator_cache = {}

        for rec in records:
            op_name = rec["operator_name"].strip()
            if op_name not in operator_cache:
                op_stmt = select(BusOperator).where(BusOperator.name == op_name)
                op = (await session.execute(op_stmt)).scalar_one_or_none()
                if not op:
                    op = BusOperator(
                        name=op_name,
                        rating=rec.get("operator_rating", 4.5),
                        is_active=True,
                    )
                    session.add(op)
                    await session.flush()
                operator_cache[op_name] = op
            operator = operator_cache[op_name]

            dep_dt = normalize_datetime_to_ist_naive(rec["departure_time"])
            arr_dt = normalize_datetime_to_ist_naive(rec["arrival_time"])

            # Bus Service
            srv_no = rec["service_number"].strip()
            srv_stmt = select(BusService).where(
                and_(
                    BusService.service_number == srv_no,
                    BusService.departure_time == dep_dt,
                )
            )
            service = (await session.execute(srv_stmt)).scalar_one_or_none()
            if not service:
                service = BusService(
                    service_number=srv_no,
                    operator_id=operator.id,
                    origin_city=rec["origin_city"].strip().title(),
                    destination_city=rec["destination_city"].strip().title(),
                    bus_type=rec["bus_type"],
                    departure_time=dep_dt,
                    arrival_time=arr_dt,
                    duration_minutes=rec["duration_minutes"],
                    amenities=",".join(rec.get("amenities", [])),
                )
                session.add(service)
                await session.flush()

                # Add boarding points
                for bp in rec.get("boarding_points", []):
                    point = BusBoardingPoint(
                        service_id=service.id,
                        point_type="BOARDING",
                        name=bp["name"],
                        landmark=bp.get("landmark"),
                        scheduled_time=normalize_datetime_to_ist_naive(bp.get("time")),
                    )
                    session.add(point)

                # Add dropping points
                for dp in rec.get("dropping_points", []):
                    point = BusBoardingPoint(
                        service_id=service.id,
                        point_type="DROPPING",
                        name=dp["name"],
                        landmark=dp.get("landmark"),
                        scheduled_time=normalize_datetime_to_ist_naive(dp.get("time")),
                    )
                    session.add(point)

            # Fares
            for f in rec.get("fares", []):
                # One UPDATE retires all current fares for this key; unlike
                # scalar_one_or_none() it cannot fail when duplicates already exist.
                await session.execute(
                    update(BusFare)
                    .where(
                        BusFare.service_id == service.id,
                        BusFare.fare_type == f["fare_type"],
                        BusFare.is_current == True,
                    )
                    .values(is_current=False)
                )

                new_fare = BusFare(
                    service_id=service.id,
                    fare_type=f["fare_type"],
                    base_fare=f["base_fare"],
                    taxes=f["taxes"],
                    total_fare=f["total_fare"],
                    seats_available=f.get("seats_available", 12),
                    window_seats_available=f.get("window_seats_available", 4),
                    is_current=True,
                )
                session.add(new_fare)

            persisted += 1

        await session.flush()
        return persisted

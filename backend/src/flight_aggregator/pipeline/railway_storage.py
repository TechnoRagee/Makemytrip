"""
Railway Storage Pipeline: ingests, archives raw payload, and stores normalized railway entities.
"""

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple
from sqlalchemy import select, and_, update
from sqlalchemy.ext.asyncio import AsyncSession

from flight_aggregator.core.logging import logger
from flight_aggregator.models.railway import RailwayStation, Train, TrainSchedule, TrainFare
from flight_aggregator.models.search import DataSource, CollectionRun, RawDataArchive
from flight_aggregator.pipeline.normalizer import normalize_datetime_to_ist_naive


STATION_METADATA = {
    "NDLS": {"name": "New Delhi Railway Station", "city": "Delhi", "state": "Delhi"},
    "NZM": {"name": "Hazrat Nizamuddin", "city": "Delhi", "state": "Delhi"},
    "MMCT": {"name": "Mumbai Central", "city": "Mumbai", "state": "Maharashtra"},
    "BDTS": {"name": "Bandra Terminus", "city": "Mumbai", "state": "Maharashtra"},
    "CSMT": {"name": "Chhatrapati Shivaji Maharaj Terminus", "city": "Mumbai", "state": "Maharashtra"},
    "SBC": {"name": "KSR Bengaluru City Junction", "city": "Bengaluru", "state": "Karnataka"},
    "MAS": {"name": "Puratchi Thalaivar Dr. M.G. Ramachandran Central", "city": "Chennai", "state": "Tamil Nadu"},
    "HWH": {"name": "Howrah Junction", "city": "Kolkata", "state": "West Bengal"},
    "HYB": {"name": "Hyderabad Deccan Nampally", "city": "Hyderabad", "state": "Telangana"},
    "JP": {"name": "Jaipur Junction", "city": "Jaipur", "state": "Rajasthan"},
    "CDG": {"name": "Chandigarh Junction", "city": "Chandigarh", "state": "Punjab"},
    "PUNE": {"name": "Pune Junction", "city": "Pune", "state": "Maharashtra"},
    "ADI": {"name": "Ahmedabad Junction", "city": "Ahmedabad", "state": "Gujarat"},
    "MAO": {"name": "Madgaon Junction", "city": "Goa", "state": "Goa"},
}


class RailwayStorage:
    @staticmethod
    async def process_and_store(
        session: AsyncSession,
        records: List[Dict[str, Any]],
        search_hash: str,
        collection_run_id: int,
    ) -> int:
        # Step 1: Raw archive storage
        raw_str = json.dumps(records)
        checksum = hashlib.sha256(raw_str.encode("utf-8")).hexdigest()
        archive = RawDataArchive(
            collection_run_id=collection_run_id,
            search_hash=search_hash,
            source_name="IRCTC_MOCK_SOURCE",
            raw_payload=raw_str,
            checksum=checksum,
        )
        session.add(archive)
        await session.flush()

        persisted = 0
        station_cache = {}

        for rec in records:
            origin_code = rec["origin_station"].strip().upper()
            dest_code = rec["destination_station"].strip().upper()

            # Origin Station
            if origin_code not in station_cache:
                s_stmt = select(RailwayStation).where(RailwayStation.station_code == origin_code)
                s = (await session.execute(s_stmt)).scalar_one_or_none()
                if not s:
                    meta = STATION_METADATA.get(origin_code, {})
                    s = RailwayStation(
                        station_code=origin_code,
                        name=meta.get("name", f"{origin_code} Junction"),
                        city=meta.get("city", origin_code),
                        state=meta.get("state", "India"),
                    )
                    session.add(s)
                    await session.flush()
                station_cache[origin_code] = s
            orig_station = station_cache[origin_code]

            # Destination Station
            if dest_code not in station_cache:
                s_stmt = select(RailwayStation).where(RailwayStation.station_code == dest_code)
                s = (await session.execute(s_stmt)).scalar_one_or_none()
                if not s:
                    meta = STATION_METADATA.get(dest_code, {})
                    s = RailwayStation(
                        station_code=dest_code,
                        name=meta.get("name", f"{dest_code} Junction"),
                        city=meta.get("city", dest_code),
                        state=meta.get("state", "India"),
                    )
                    session.add(s)
                    await session.flush()
                station_cache[dest_code] = s
            dest_station = station_cache[dest_code]

            # Train
            t_num = rec["train_number"].strip()
            t_stmt = select(Train).where(Train.train_number == t_num)
            train = (await session.execute(t_stmt)).scalar_one_or_none()
            if not train:
                train = Train(
                    train_number=t_num,
                    name=rec["name"],
                    train_type=rec["train_type"],
                )
                session.add(train)
                await session.flush()

            dep_dt = normalize_datetime_to_ist_naive(rec["departure_time"])
            arr_dt = normalize_datetime_to_ist_naive(rec["arrival_time"])

            # Train Schedule
            sched_stmt = select(TrainSchedule).where(
                and_(
                    TrainSchedule.train_id == train.id,
                    TrainSchedule.origin_station_id == orig_station.id,
                    TrainSchedule.destination_station_id == dest_station.id,
                    TrainSchedule.departure_time == dep_dt,
                )
            )
            sched = (await session.execute(sched_stmt)).scalar_one_or_none()
            if not sched:
                sched = TrainSchedule(
                    train_id=train.id,
                    origin_station_id=orig_station.id,
                    destination_station_id=dest_station.id,
                    departure_time=dep_dt,
                    arrival_time=arr_dt,
                    duration_minutes=rec["duration_minutes"],
                    distance_km=rec.get("distance_km"),
                )
                session.add(sched)
                await session.flush()

            # Fares
            for f in rec["fares"]:
                # One UPDATE retires all current fares for this key; unlike
                # scalar_one_or_none() it cannot fail when duplicates already exist.
                await session.execute(
                    update(TrainFare)
                    .where(
                        TrainFare.schedule_id == sched.id,
                        TrainFare.travel_class == f["travel_class"],
                        TrainFare.quota == f["quota"],
                        TrainFare.is_current == True,
                    )
                    .values(is_current=False)
                )

                new_fare = TrainFare(
                    schedule_id=sched.id,
                    travel_class=f["travel_class"],
                    quota=f["quota"],
                    base_fare=f["base_fare"],
                    taxes=f["taxes"],
                    total_fare=f["total_fare"],
                    availability_status=f["availability_status"],
                    is_current=True,
                )
                session.add(new_fare)

            persisted += 1

        await session.flush()
        return persisted

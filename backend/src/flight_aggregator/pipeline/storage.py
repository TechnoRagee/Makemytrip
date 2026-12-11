"""
Pipeline storage orchestrator: archives raw data and stores normalized ORM records.
"""

import hashlib
import json
from datetime import datetime, timezone
from typing import List, Tuple
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from flight_aggregator.core.logging import logger
from flight_aggregator.schemas.raw import RawCollectionBatch, RawFlightItem
from flight_aggregator.pipeline.normalizer import (
    normalize_flight_number,
    normalize_datetime_to_ist_naive,
    normalize_duration,
    normalize_currency_to_target,
)
from flight_aggregator.pipeline.validator import validate_raw_flight
from flight_aggregator.pipeline.deduplicator import deduplicate_raw_batch
from flight_aggregator.models.aviation import Airline, Airport, Aircraft, Route
from flight_aggregator.models.flight import Flight, FlightStatus
from flight_aggregator.models.fare import FareClass, FlightFare
from flight_aggregator.models.search import (
    DataSource,
    CollectionRun,
    RawDataArchive,
    SearchResult,
)

KNOWN_AIRPORTS_METADATA = {
    "GOI": {"name": "Dabolim Airport", "city": "Goa", "country": "India"},
    "GOX": {"name": "Manohar International Airport", "city": "Mopa, Goa", "country": "India"},
    "PNQ": {"name": "Pune Airport", "city": "Pune", "country": "India"},
    "JAI": {"name": "Jaipur International Airport", "city": "Jaipur", "country": "India"},
    "IXC": {"name": "Shaheed Bhagat Singh International Airport", "city": "Chandigarh", "country": "India"},
    "AMD": {"name": "Sardar Vallabhbhai Patel International Airport", "city": "Ahmedabad", "country": "India"},
    "COK": {"name": "Cochin International Airport", "city": "Kochi", "country": "India"},
    "SXR": {"name": "Sheikh ul-Alam International Airport", "city": "Srinagar", "country": "India"},
    "PAT": {"name": "Jay Prakash Narayan Airport", "city": "Patna", "country": "India"},
    "LKO": {"name": "Chaudhary Charan Singh International Airport", "city": "Lucknow", "country": "India"},
    "VNS": {"name": "Lal Bahadur Shastri International Airport", "city": "Varanasi", "country": "India"},
    "GAU": {"name": "Lokpriya Gopinath Bordoloi International Airport", "city": "Guwahati", "country": "India"},
    "BBI": {"name": "Biju Patnaik International Airport", "city": "Bhubaneswar", "country": "India"},
    "IXB": {"name": "Bagdogra International Airport", "city": "Siliguri", "country": "India"},
    "IXR": {"name": "Birsa Munda Airport", "city": "Ranchi", "country": "India"},
    "IDR": {"name": "Devi Ahilyabai Holkar Airport", "city": "Indore", "country": "India"},
    "NAG": {"name": "Dr. Babasaheb Ambedkar International Airport", "city": "Nagpur", "country": "India"},
    "TRV": {"name": "Thiruvananthapuram International Airport", "city": "Thiruvananthapuram", "country": "India"},
    "SIN": {"name": "Changi Airport", "city": "Singapore", "country": "Singapore"},
    "BKK": {"name": "Suvarnabhumi Airport", "city": "Bangkok", "country": "Thailand"},
}


class PipelineStorage:
    @staticmethod
    async def process_and_store_batch(
        session: AsyncSession,
        batch: RawCollectionBatch,
        collection_run_id: int,
    ) -> Tuple[int, int]:
        """
        Orchestrates full ingestion pipeline:
        1. Raw archive storage for auditing/replay
        2. Deduplication
        3. Validation
        4. Normalization and relational DB persistence
        Returns (persisted_count, rejected_count).
        """
        # Step 1: Store raw data archive
        search_hash = batch.search_params.get("search_hash", "default")
        raw_json_str = batch.model_dump_json()
        checksum = hashlib.sha256(raw_json_str.encode("utf-8")).hexdigest()

        archive_entry = RawDataArchive(
            collection_run_id=collection_run_id,
            search_hash=search_hash,
            source_name=batch.source_name,
            raw_payload=raw_json_str,
            checksum=checksum,
        )
        session.add(archive_entry)
        await session.flush()

        # Step 2: Deduplication
        deduped_items, dup_count = deduplicate_raw_batch(batch.raw_records)
        logger.info(f"Batch received {len(batch.raw_records)} items, {dup_count} duplicates dropped.")

        persisted = 0
        rejected = 0

        # Cache reference models in-memory during batch to minimize queries
        airline_cache = {}
        airport_cache = {}
        fare_class_cache = {}

        for item in deduped_items:
            # Step 3: Validation
            val = validate_raw_flight(item)
            if not val.is_valid:
                logger.warning(f"Item rejected due to validation failure: {val.errors}")
                rejected += 1
                continue

            # Step 4: Normalization
            flight_no = normalize_flight_number(item.source_flight_no)
            origin_code = (item.source_origin or "").strip().upper()
            dest_code = (item.source_dest or "").strip().upper()

            # Datetimes
            dep_ist = normalize_datetime_to_ist_naive(item.source_dep_time)
            arr_ist = normalize_datetime_to_ist_naive(item.source_arr_time)
            duration_mins = normalize_duration(item.source_duration_str)
            if duration_mins <= 0 and arr_ist > dep_ist:
                duration_mins = int((arr_ist - dep_ist).total_seconds() / 60)

            # Currency normalization
            target_curr = "INR"
            total_fare_norm, _ = normalize_currency_to_target(
                amount=item.source_price or 0.0,
                source_curr=item.source_currency or "INR",
                target_curr=target_curr,
            )
            taxes_norm, _ = normalize_currency_to_target(
                amount=item.source_taxes or 0.0,
                source_curr=item.source_currency or "INR",
                target_curr=target_curr,
            )
            base_fare_norm = max(0.0, total_fare_norm - taxes_norm)

            # Look up or create Airline
            airline_code = flight_no.split("-")[0] if "-" in flight_no else (item.source_airline or "XX")[:3].upper()
            if airline_code not in airline_cache:
                stmt = select(Airline).where(Airline.iata_code == airline_code)
                res = await session.execute(stmt)
                al = res.scalar_one_or_none()
                if not al:
                    al = Airline(
                        iata_code=airline_code,
                        name=item.source_airline or f"Airline {airline_code}",
                        country="India",
                        is_active=True,
                    )
                    session.add(al)
                    await session.flush()
                airline_cache[airline_code] = al
            airline = airline_cache[airline_code]

            # Look up or create Origin Airport
            if origin_code not in airport_cache:
                stmt = select(Airport).where(Airport.iata_code == origin_code)
                res = await session.execute(stmt)
                ap = res.scalar_one_or_none()
                if not ap:
                    meta = KNOWN_AIRPORTS_METADATA.get(origin_code, {})
                    ap = Airport(
                        iata_code=origin_code,
                        name=meta.get("name", f"{origin_code} Airport"),
                        city=meta.get("city", origin_code),
                        country=meta.get("country", "India"),
                        timezone=meta.get("timezone", "Asia/Kolkata"),
                    )
                    session.add(ap)
                    await session.flush()
                airport_cache[origin_code] = ap
            origin_ap = airport_cache[origin_code]

            # Look up or create Destination Airport
            if dest_code not in airport_cache:
                stmt = select(Airport).where(Airport.iata_code == dest_code)
                res = await session.execute(stmt)
                ap = res.scalar_one_or_none()
                if not ap:
                    meta = KNOWN_AIRPORTS_METADATA.get(dest_code, {})
                    ap = Airport(
                        iata_code=dest_code,
                        name=meta.get("name", f"{dest_code} Airport"),
                        city=meta.get("city", dest_code),
                        country=meta.get("country", "India"),
                        timezone=meta.get("timezone", "Asia/Kolkata"),
                    )
                    session.add(ap)
                    await session.flush()
                airport_cache[dest_code] = ap
            dest_ap = airport_cache[dest_code]

            # Look up or create Route
            route_stmt = select(Route).where(
                and_(
                    Route.origin_airport_id == origin_ap.id,
                    Route.destination_airport_id == dest_ap.id,
                )
            )
            route_res = await session.execute(route_stmt)
            route = route_res.scalar_one_or_none()
            if not route:
                route = Route(
                    origin_airport_id=origin_ap.id,
                    destination_airport_id=dest_ap.id,
                )
                session.add(route)
                await session.flush()

            # Look up or create Flight record
            flight_stmt = select(Flight).where(
                and_(
                    Flight.flight_number == flight_no,
                    Flight.route_id == route.id,
                    Flight.departure_time == dep_ist,
                )
            )
            f_res = await session.execute(flight_stmt)
            flight = f_res.scalar_one_or_none()

            stops_val = item.source_stops or 0
            stopovers_str = ",".join(item.source_stopovers) if item.source_stopovers else None

            if not flight:
                flight = Flight(
                    flight_number=flight_no,
                    airline_id=airline.id,
                    route_id=route.id,
                    departure_time=dep_ist,
                    arrival_time=arr_ist,
                    duration_minutes=duration_mins,
                    stops=stops_val,
                    stopover_airports=stopovers_str,
                    terminal_origin=item.source_terminal_origin,
                    terminal_destination=item.source_terminal_dest,
                    flight_status="SCHEDULED",
                )
                session.add(flight)
                await session.flush()
            else:
                flight.arrival_time = arr_ist
                flight.duration_minutes = duration_mins
                flight.stops = stops_val
                flight.stopover_airports = stopovers_str

            # Look up or create FareClass
            fare_code = (item.source_fare_type or "SAVER").upper()
            cabin = (item.source_cabin_class or "ECONOMY").upper()
            fc_key = f"{fare_code}:{cabin}"
            if fc_key not in fare_class_cache:
                stmt = select(FareClass).where(
                    and_(FareClass.code == fare_code, FareClass.cabin_class == cabin)
                )
                res = await session.execute(stmt)
                fc = res.scalar_one_or_none()
                if not fc:
                    fc = FareClass(
                        code=fare_code,
                        cabin_class=cabin,
                        name=f"{cabin.title()} {fare_code.title()}",
                        baggage_cabin="7 kg",
                        baggage_checkin=item.source_baggage or "15 kg",
                        is_refundable=item.source_refundable or False,
                    )
                    session.add(fc)
                    await session.flush()
                fare_class_cache[fc_key] = fc
            fare_class = fare_class_cache[fc_key]

            # Invalidate older current fares for this flight & fare class
            fare_update_stmt = select(FlightFare).where(
                and_(
                    FlightFare.flight_id == flight.id,
                    FlightFare.fare_class_id == fare_class.id,
                    FlightFare.is_current == True,
                )
            )
            fare_res = await session.execute(fare_update_stmt)
            existing_fares = fare_res.scalars().all()
            for old_fare in existing_fares:
                old_fare.is_current = False

            # Insert new FlightFare record (historical auditing)
            new_fare = FlightFare(
                flight_id=flight.id,
                fare_class_id=fare_class.id,
                base_fare=base_fare_norm,
                taxes=taxes_norm,
                total_fare=total_fare_norm,
                currency=target_curr,
                seats_available=item.source_seats,
                booking_deep_link=item.source_deep_link,
                is_current=True,
            )
            session.add(new_fare)

            # Record in SearchResult
            sr = SearchResult(
                search_hash=search_hash,
                origin=origin_code,
                destination=dest_code,
                departure_date=dep_ist.date(),
                flight_id=flight.id,
                collection_run_id=collection_run_id,
            )
            session.add(sr)
            persisted += 1

        await session.flush()
        return persisted, rejected

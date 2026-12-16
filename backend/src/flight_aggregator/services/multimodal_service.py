"""
Multi-Modal Search & Comparison Service:
Executes parallel searches across Flights, Trains, and Buses, normalizes results,
and computes unified comparative rankings (cheapest, fastest, and best balance).
"""

import asyncio
from datetime import date
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession

from flight_aggregator.core.database import AsyncSessionFactory
from flight_aggregator.core.logging import logger
from flight_aggregator.schemas.search import FlightSearchRequest
from flight_aggregator.schemas.railway import TrainSearchRequest
from flight_aggregator.schemas.bus import BusSearchRequest
from flight_aggregator.schemas.request_builder import build_request_model
from flight_aggregator.schemas.multimodal import (
    TravelModeEnum,
    MultiModalTripOption,
    TripSummary,
    MultiModalSearchResponse,
)
from flight_aggregator.services.flight_service import FlightService
from flight_aggregator.services.train_service import TrainService
from flight_aggregator.services.bus_service import BusService
from flight_aggregator.services.location_resolver import SmartLocationResolver


def _format_duration(minutes: int) -> str:
    hours = minutes // 60
    mins = minutes % 60
    if hours > 0 and mins > 0:
        return f"{hours}h {mins:02d}m"
    elif hours > 0:
        return f"{hours}h"
    return f"{mins}m"


def _unknown_availability(fares: list) -> str:
    return "Availability not published" if fares else "Fare unavailable"


def _price_order(option: MultiModalTripOption) -> float:
    """Options without a published fare come last."""
    return float("inf") if option.starting_price is None else option.starting_price


class MultiModalService:
    @classmethod
    async def compare_trips(
        cls,
        origin: str,
        destination: str,
        travel_date: date,
        sort_by: str = "price",
    ) -> MultiModalSearchResponse:
        """
        Coordinates cross-modal search across Flights, Trains, and Buses.
        Resolves city names/codes across modes, runs search workers concurrently,
        and aggregates into unified MultiModalTripOption entries.
        """
        orig_resolved = SmartLocationResolver.resolve(origin)
        dest_resolved = SmartLocationResolver.resolve(destination)

        # Build sub-requests (unresolvable/invalid user locations -> 422, not 500)
        flight_req = build_request_model(
            FlightSearchRequest,
            origin=orig_resolved.airport_code,
            destination=dest_resolved.airport_code,
            departure_date=travel_date,
            page=1,
            page_size=20,
        )

        train_req = build_request_model(
            TrainSearchRequest,
            origin=orig_resolved.station_code,
            destination=dest_resolved.station_code,
            travel_date=travel_date,
            page=1,
            page_size=20,
        )

        bus_req = build_request_model(
            BusSearchRequest,
            origin=orig_resolved.city,
            destination=dest_resolved.city,
            travel_date=travel_date,
            page=1,
            page_size=20,
        )

        async def _fetch_flights():
            try:
                async with AsyncSessionFactory() as session:
                    res = await FlightService.search(session, flight_req)
                    return res.flights
            except Exception as e:
                logger.warning(f"MultiModal: Flight search failed for {orig_resolved.airport_code}->{dest_resolved.airport_code}: {e}")
                return []

        async def _fetch_trains():
            try:
                async with AsyncSessionFactory() as session:
                    res = await TrainService.search(session, train_req)
                    return res.trains
            except Exception as e:
                logger.warning(f"MultiModal: Train search failed for {orig_resolved.station_code}->{dest_resolved.station_code}: {e}")
                return []

        async def _fetch_buses():
            try:
                async with AsyncSessionFactory() as session:
                    res = await BusService.search(session, bus_req)
                    return res.buses
            except Exception as e:
                logger.warning(f"MultiModal: Bus search failed for {orig_resolved.city}->{dest_resolved.city}: {e}")
                return []

        flights, trains, buses = await asyncio.gather(
            _fetch_flights(),
            _fetch_trains(),
            _fetch_buses(),
        )

        options: List[MultiModalTripOption] = []

        # 1. Transform Flights
        for f in flights:
            fares = f.fares
            min_fare = min([fare.total_fare for fare in fares]) if fares else None
            seats_left = sum([fare.seats_available or 0 for fare in fares])
            seats_known = any(fare.seats_available is not None for fare in fares)
            options.append(
                MultiModalTripOption(
                    mode=TravelModeEnum.FLIGHT,
                    provider_name=f.airline.name,
                    service_identifier=f.flight_number,
                    origin_display=f"{f.origin.city} ({f.origin.iata_code})",
                    destination_display=f"{f.destination.city} ({f.destination.iata_code})",
                    departure_time=f.departure_time,
                    arrival_time=f.arrival_time,
                    duration_minutes=f.duration_minutes,
                    duration_formatted=_format_duration(f.duration_minutes),
                    starting_price=min_fare,
                    currency="INR",
                    availability_summary=f"{seats_left} seats remaining" if seats_known else _unknown_availability(fares),
                    deep_link=f"/flights/{f.id}",
                )
            )

        # 2. Transform Trains
        for t in trains:
            fares = t.fares
            min_fare = min([fare.total_fare for fare in fares]) if fares else None
            best_avail = fares[0].availability_status if fares else _unknown_availability(fares)
            options.append(
                MultiModalTripOption(
                    mode=TravelModeEnum.TRAIN,
                    provider_name=t.name,
                    service_identifier=t.train_number,
                    origin_display=f"{t.origin.city} ({t.origin.station_code})",
                    destination_display=f"{t.destination.city} ({t.destination.station_code})",
                    departure_time=t.departure_time,
                    arrival_time=t.arrival_time,
                    duration_minutes=t.duration_minutes,
                    duration_formatted=_format_duration(t.duration_minutes),
                    starting_price=min_fare,
                    currency="INR",
                    availability_summary=best_avail,
                    deep_link=f"/trains/{t.id}",
                )
            )

        # 3. Transform Buses
        for b in buses:
            fares = b.fares
            min_fare = min([fare.total_fare for fare in fares]) if fares else None
            seats = fares[0].seats_available if fares else None
            availability = f"{seats} seats" if seats is not None else _unknown_availability(fares)
            options.append(
                MultiModalTripOption(
                    mode=TravelModeEnum.BUS,
                    provider_name=b.operator.name,
                    service_identifier=b.service_number,
                    origin_display=b.origin_city,
                    destination_display=b.destination_city,
                    departure_time=b.departure_time,
                    arrival_time=b.arrival_time,
                    duration_minutes=b.duration_minutes,
                    duration_formatted=_format_duration(b.duration_minutes),
                    starting_price=min_fare,
                    currency="INR",
                    availability_summary=f"{availability} ({b.bus_type.replace('_', ' ')})",
                    deep_link=f"/buses/{b.id}",
                )
            )

        # Sorting
        sort_lower = sort_by.lower()
        if sort_lower in ("duration", "fastest"):
            options.sort(key=lambda o: o.duration_minutes)
        elif sort_lower in ("departure", "time"):
            options.sort(key=lambda o: o.departure_time)
        else:  # default price / cheapest
            options.sort(key=_price_order)

        # Summary Computation
        priced = [o for o in options if o.starting_price is not None]
        cheapest_opt = min(priced, key=_price_order) if priced else None
        fastest_opt = min(options, key=lambda o: o.duration_minutes) if options else None

        breakdown = {
            TravelModeEnum.FLIGHT.value: len(flights),
            TravelModeEnum.TRAIN.value: len(trains),
            TravelModeEnum.BUS.value: len(buses),
        }

        summary = TripSummary(
            cheapest_mode=cheapest_opt.mode.value if cheapest_opt else None,
            cheapest_price=cheapest_opt.starting_price if cheapest_opt else None,
            fastest_mode=fastest_opt.mode.value if fastest_opt else None,
            fastest_duration_minutes=fastest_opt.duration_minutes if fastest_opt else None,
            total_options_found=len(options),
            breakdown_by_mode=breakdown,
        )

        return MultiModalSearchResponse(
            origin=orig_resolved.city,
            destination=dest_resolved.city,
            travel_date=travel_date,
            summary=summary,
            ranked_options=options,
        )

"""
Mock Fixture Flight Source.
Generates realistic, deterministic flight batches for development, load testing and CI.
"""

import hashlib
import json
from datetime import datetime, time, timedelta, timezone
from typing import List
from flight_aggregator.schemas.search import FlightSearchRequest
from flight_aggregator.schemas.raw import RawCollectionBatch, RawFlightItem
from flight_aggregator.sources.base import BaseFlightSource


AIRLINES_CATALOG = [
    {"code": "6E", "name": "IndiGo", "aircraft": "Airbus A321neo"},
    {"code": "AI", "name": "Air India", "aircraft": "Boeing 787-8 Dreamliner"},
    {"code": "SG", "name": "SpiceJet", "aircraft": "Boeing 737 MAX 8"},
    {"code": "IX", "name": "Air India Express", "aircraft": "Boeing 737-800"},
    {"code": "QP", "name": "Akasa Air", "aircraft": "Boeing 737 MAX 8"},
]

# Real MakeMyTrip Corridor Schedules & Live Fares
MAKEMYTRIP_CORRIDORS = {
    ("DEL", "GOI"): [
        {"airline": "IndiGo", "flight_no": "6E-357", "dep": time(19, 30), "dur": 150, "stops": 0, "stopovers": [], "aircraft": "Airbus A321neo", "term_orig": "T3", "term_dest": "T1", "price": 9261.0},
        {"airline": "IndiGo", "flight_no": "6E-5096", "dep": time(15, 5), "dur": 380, "stops": 1, "stopovers": ["NMI"], "aircraft": "Airbus A320neo", "term_orig": "T3", "term_dest": "T1", "price": 9596.0},
        {"airline": "IndiGo", "flight_no": "6E-2150", "dep": time(16, 55), "dur": 155, "stops": 0, "stopovers": [], "aircraft": "Airbus A321neo", "term_orig": "T3", "term_dest": "T1", "price": 9681.0},
        {"airline": "Air India Express", "flight_no": "IX-1817", "dep": time(19, 30), "dur": 160, "stops": 0, "stopovers": [], "aircraft": "Boeing 737 MAX 8", "term_orig": "T3", "term_dest": "T1", "price": 9684.0},
        {"airline": "Air India Express", "flight_no": "IX-1108", "dep": time(5, 0), "dur": 145, "stops": 0, "stopovers": [], "aircraft": "Boeing 737-800", "term_orig": "T3", "term_dest": "T1", "price": 9800.0},
        {"airline": "IndiGo", "flight_no": "6E-6443", "dep": time(9, 0), "dur": 570, "stops": 1, "stopovers": ["NAG"], "aircraft": "Airbus A320neo", "term_orig": "T3", "term_dest": "T1", "price": 9803.0},
        {"airline": "SpiceJet", "flight_no": "SG-8169", "dep": time(11, 20), "dur": 165, "stops": 0, "stopovers": [], "aircraft": "Boeing 737-800", "term_orig": "T3", "term_dest": "T1", "price": 9950.0},
        {"airline": "Akasa Air", "flight_no": "QP-1314", "dep": time(13, 45), "dur": 150, "stops": 0, "stopovers": [], "aircraft": "Boeing 737 MAX 8", "term_orig": "T2", "term_dest": "T1", "price": 10190.0},
        {"airline": "Air India", "flight_no": "AI-849", "dep": time(9, 20), "dur": 160, "stops": 0, "stopovers": [], "aircraft": "Airbus A320neo", "term_orig": "T3", "term_dest": "T1", "price": 10450.0},
    ],
    ("DEL", "BOM"): [
        {"airline": "Akasa Air", "flight_no": "QP-1102", "dep": time(7, 15), "dur": 140, "stops": 0, "stopovers": [], "aircraft": "Boeing 737 MAX 8", "term_orig": "T2", "term_dest": "T1", "price": 4690.0},
        {"airline": "Air India Express", "flight_no": "IX-172", "dep": time(20, 30), "dur": 135, "stops": 0, "stopovers": [], "aircraft": "Boeing 737-800", "term_orig": "T3", "term_dest": "T2", "price": 4750.0},
        {"airline": "IndiGo", "flight_no": "6E-204", "dep": time(6, 0), "dur": 135, "stops": 0, "stopovers": [], "aircraft": "Airbus A321neo", "term_orig": "T3", "term_dest": "T2", "price": 4850.0},
        {"airline": "SpiceJet", "flight_no": "SG-8169", "dep": time(14, 15), "dur": 135, "stops": 0, "stopovers": [], "aircraft": "Boeing 737-800", "term_orig": "T3", "term_dest": "T2", "price": 4920.0},
        {"airline": "IndiGo", "flight_no": "6E-5318", "dep": time(18, 0), "dur": 135, "stops": 0, "stopovers": [], "aircraft": "Airbus A320neo", "term_orig": "T3", "term_dest": "T2", "price": 5200.0},
        {"airline": "Air India", "flight_no": "AI-805", "dep": time(9, 45), "dur": 135, "stops": 0, "stopovers": [], "aircraft": "Boeing 787-8 Dreamliner", "term_orig": "T3", "term_dest": "T2", "price": 5420.0},
    ],
    ("DEL", "BLR"): [
        {"airline": "Akasa Air", "flight_no": "QP-1422", "dep": time(12, 20), "dur": 165, "stops": 0, "stopovers": [], "aircraft": "Boeing 737 MAX 8", "term_orig": "T2", "term_dest": "T1", "price": 5290.0},
        {"airline": "Air India Express", "flight_no": "IX-1345", "dep": time(19, 50), "dur": 165, "stops": 0, "stopovers": [], "aircraft": "Boeing 737 MAX 8", "term_orig": "T3", "term_dest": "T1", "price": 5380.0},
        {"airline": "IndiGo", "flight_no": "6E-5031", "dep": time(6, 30), "dur": 165, "stops": 0, "stopovers": [], "aircraft": "Airbus A321neo", "term_orig": "T3", "term_dest": "T1", "price": 5480.0},
        {"airline": "Air India", "flight_no": "AI-506", "dep": time(9, 45), "dur": 165, "stops": 0, "stopovers": [], "aircraft": "Airbus A320neo", "term_orig": "T3", "term_dest": "T1", "price": 6150.0},
    ],
    ("BOM", "GOI"): [
        {"airline": "Akasa Air", "flight_no": "QP-1358", "dep": time(8, 20), "dur": 75, "stops": 0, "stopovers": [], "aircraft": "Boeing 737 MAX 8", "term_orig": "T1", "term_dest": "GOX", "price": 3190.0},
        {"airline": "IndiGo", "flight_no": "6E-5104", "dep": time(12, 10), "dur": 75, "stops": 0, "stopovers": [], "aircraft": "Airbus A320neo", "term_orig": "T1", "term_dest": "T1", "price": 3340.0},
        {"airline": "Air India Express", "flight_no": "IX-732", "dep": time(16, 45), "dur": 75, "stops": 0, "stopovers": [], "aircraft": "Boeing 737-800", "term_orig": "T2", "term_dest": "GOX", "price": 3480.0},
        {"airline": "Air India", "flight_no": "AI-661", "dep": time(19, 15), "dur": 75, "stops": 0, "stopovers": [], "aircraft": "Airbus A320neo", "term_orig": "T2", "term_dest": "T1", "price": 4120.0},
    ],
    ("DEL", "CCU"): [
        {"airline": "IndiGo", "flight_no": "6E-205", "dep": time(6, 45), "dur": 135, "stops": 0, "stopovers": [], "aircraft": "Airbus A321neo", "term_orig": "T3", "term_dest": "T2", "price": 4850.0},
        {"airline": "SpiceJet", "flight_no": "SG-8263", "dep": time(10, 30), "dur": 135, "stops": 0, "stopovers": [], "aircraft": "Boeing 737-800", "term_orig": "T3", "term_dest": "T2", "price": 4920.0},
        {"airline": "Air India Express", "flight_no": "IX-918", "dep": time(14, 15), "dur": 135, "stops": 0, "stopovers": [], "aircraft": "Boeing 737 MAX 8", "term_orig": "T3", "term_dest": "T2", "price": 5100.0},
        {"airline": "Air India", "flight_no": "AI-701", "dep": time(18, 0), "dur": 135, "stops": 0, "stopovers": [], "aircraft": "Airbus A320neo", "term_orig": "T3", "term_dest": "T2", "price": 5750.0},
    ],
    ("DEL", "HYD"): [
        {"airline": "IndiGo", "flight_no": "6E-512", "dep": time(7, 0), "dur": 135, "stops": 0, "stopovers": [], "aircraft": "Airbus A321neo", "term_orig": "T3", "term_dest": "T1", "price": 4950.0},
        {"airline": "Akasa Air", "flight_no": "QP-1402", "dep": time(11, 45), "dur": 135, "stops": 0, "stopovers": [], "aircraft": "Boeing 737 MAX 8", "term_orig": "T2", "term_dest": "T1", "price": 5050.0},
        {"airline": "Air India Express", "flight_no": "IX-852", "dep": time(16, 20), "dur": 135, "stops": 0, "stopovers": [], "aircraft": "Boeing 737-800", "term_orig": "T3", "term_dest": "T1", "price": 5200.0},
        {"airline": "Air India", "flight_no": "AI-544", "dep": time(19, 50), "dur": 135, "stops": 0, "stopovers": [], "aircraft": "Airbus A320neo", "term_orig": "T3", "term_dest": "T1", "price": 5850.0},
    ],
    ("DEL", "MAA"): [
        {"airline": "IndiGo", "flight_no": "6E-2005", "dep": time(6, 15), "dur": 165, "stops": 0, "stopovers": [], "aircraft": "Airbus A321neo", "term_orig": "T3", "term_dest": "T1", "price": 5480.0},
        {"airline": "Air India Express", "flight_no": "IX-614", "dep": time(13, 10), "dur": 165, "stops": 0, "stopovers": [], "aircraft": "Boeing 737 MAX 8", "term_orig": "T3", "term_dest": "T1", "price": 5600.0},
        {"airline": "Akasa Air", "flight_no": "QP-1512", "dep": time(17, 30), "dur": 165, "stops": 0, "stopovers": [], "aircraft": "Boeing 737 MAX 8", "term_orig": "T2", "term_dest": "T1", "price": 5750.0},
        {"airline": "Air India", "flight_no": "AI-540", "dep": time(20, 20), "dur": 165, "stops": 0, "stopovers": [], "aircraft": "Airbus A320neo", "term_orig": "T3", "term_dest": "T1", "price": 6350.0},
    ],
    ("DEL", "JAI"): [
        {"airline": "IndiGo", "flight_no": "6E-2051", "dep": time(8, 10), "dur": 55, "stops": 0, "stopovers": [], "aircraft": "ATR-72 / A320neo", "term_orig": "T3", "term_dest": "T2", "price": 2350.0},
        {"airline": "SpiceJet", "flight_no": "SG-2931", "dep": time(13, 20), "dur": 55, "stops": 0, "stopovers": [], "aircraft": "De Havilland Q400", "term_orig": "T3", "term_dest": "T2", "price": 2490.0},
        {"airline": "Air India", "flight_no": "AI-491", "dep": time(17, 45), "dur": 55, "stops": 0, "stopovers": [], "aircraft": "Airbus A320neo", "term_orig": "T3", "term_dest": "T2", "price": 3150.0},
    ],
    ("DEL", "VNS"): [
        {"airline": "IndiGo", "flight_no": "6E-2214", "dep": time(7, 30), "dur": 85, "stops": 0, "stopovers": [], "aircraft": "Airbus A320neo", "term_orig": "T3", "term_dest": "T1", "price": 3850.0},
        {"airline": "SpiceJet", "flight_no": "SG-2986", "dep": time(12, 15), "dur": 85, "stops": 0, "stopovers": [], "aircraft": "Boeing 737-800", "term_orig": "T3", "term_dest": "T1", "price": 3990.0},
        {"airline": "Air India", "flight_no": "AI-406", "dep": time(16, 50), "dur": 85, "stops": 0, "stopovers": [], "aircraft": "Airbus A320neo", "term_orig": "T3", "term_dest": "T1", "price": 4650.0},
    ],
}


class MockFlightSource(BaseFlightSource):
    @property
    def name(self) -> str:
        return "MOCK_FIXTURE_SOURCE"

    @property
    def source_type(self) -> str:
        return "MOCK"

    @property
    def confidence_score(self) -> float:
        return 1.0

    async def collect(self, request: FlightSearchRequest) -> RawCollectionBatch:
        records: List[RawFlightItem] = []
        dep_date = request.departure_date
        corridor_key = (request.origin.upper(), request.destination.upper())

        # Check if corridor template exists
        if corridor_key in MAKEMYTRIP_CORRIDORS:
            flights_data = MAKEMYTRIP_CORRIDORS[corridor_key]
            cabin_multiplier = 1.0 if request.cabin_class.value == "ECONOMY" else (2.4 if request.cabin_class.value == "BUSINESS" else 1.5)

            for idx, item_spec in enumerate(flights_data):
                dep_dt = datetime.combine(dep_date, item_spec["dep"])
                arr_dt = dep_dt + timedelta(minutes=item_spec["dur"])

                final_price = round(item_spec["price"] * cabin_multiplier, 2)
                base_price = round(final_price / 1.18, 2)
                taxes = round(final_price - base_price, 2)

                item = RawFlightItem(
                    source_airline=item_spec["airline"],
                    source_flight_no=item_spec["flight_no"],
                    source_origin=request.origin,
                    source_dest=request.destination,
                    source_dep_time=dep_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    source_arr_time=arr_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    source_duration_str=f"{item_spec['dur'] // 60}h {item_spec['dur'] % 60}m",
                    source_stops=item_spec["stops"],
                    source_stopovers=item_spec["stopovers"],
                    source_aircraft=item_spec["aircraft"],
                    source_terminal_origin=item_spec["term_orig"],
                    source_terminal_dest=item_spec["term_dest"],
                    source_price=final_price,
                    source_taxes=taxes,
                    source_currency="INR",
                    source_cabin_class=request.cabin_class.value,
                    source_fare_type="SAVER" if idx % 2 == 0 else "FLEXI",
                    source_baggage="15 kg check-in, 7 kg cabin",
                    source_refundable=(idx % 2 != 0),
                    source_seats=9 - (idx % 7),
                    source_deep_link=f"https://www.makemytrip.com/flight/search?itinerary={request.origin}-{request.destination}-{dep_date.strftime('%d/%m/%Y')}&tripType=O&paxType=A-1_C-0_I-0&intl=false&cabinClass=E",
                    extra_fields={"mmt_matched": True},
                )
                records.append(item)
        else:
            # Fallback generic corridor
            departures = [
                (time(6, 15), 130, 0, []),
                (time(8, 45), 140, 0, []),
                (time(11, 30), 220, 1, ["HYD"]),
                (time(14, 10), 125, 0, []),
                (time(17, 40), 135, 0, []),
                (time(20, 15), 130, 0, []),
                (time(22, 00), 185, 1, ["NAG"]),
            ]
            for idx, (dep_time, duration_mins, stops, stopovers) in enumerate(departures):
                airline_info = AIRLINES_CATALOG[idx % len(AIRLINES_CATALOG)]
                flight_num = f"{airline_info['code']}-{100 + idx * 42}"
                dep_dt = datetime.combine(dep_date, dep_time)
                arr_dt = dep_dt + timedelta(minutes=duration_mins)

                base_multiplier = 1.0 if request.cabin_class.value == "ECONOMY" else (2.4 if request.cabin_class.value == "BUSINESS" else 1.5)
                base_price = (4800 + (idx * 520)) * base_multiplier
                taxes = round(base_price * 0.18, 2)
                total_price = round(base_price + taxes, 2)

                item = RawFlightItem(
                    source_airline=airline_info["name"],
                    source_flight_no=flight_num,
                    source_origin=request.origin,
                    source_dest=request.destination,
                    source_dep_time=dep_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    source_arr_time=arr_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    source_duration_str=f"{duration_mins // 60}h {duration_mins % 60}m",
                    source_stops=stops,
                    source_stopovers=stopovers,
                    source_aircraft=airline_info["aircraft"],
                    source_terminal_origin="T3" if request.origin in ("DEL", "BOM") else "T1",
                    source_terminal_dest="T2" if request.destination in ("BOM", "DEL") else "T1",
                    source_price=total_price,
                    source_taxes=taxes,
                    source_currency="INR",
                    source_cabin_class=request.cabin_class.value,
                    source_fare_type="SAVER" if idx % 2 == 0 else "FLEXI",
                    source_baggage="15 kg check-in, 7 kg cabin",
                    source_refundable=(idx % 2 != 0),
                    source_seats=9 - (idx % 7),
                    source_deep_link=f"https://www.makemytrip.com/flight/search?itinerary={request.origin}-{request.destination}-{dep_date.strftime('%d/%m/%Y')}&tripType=O&paxType=A-1_C-0_I-0&intl=false&cabinClass=E",
                    extra_fields={"codeshare": None if idx % 3 != 0 else f"AI-{900+idx}"},
                )
                records.append(item)

        batch_json = json.dumps([r.model_dump() for r in records])
        checksum = hashlib.sha256(batch_json.encode("utf-8")).hexdigest()

        return RawCollectionBatch(
            source_name=self.name,
            search_params={
                "origin": request.origin,
                "destination": request.destination,
                "departure_date": str(request.departure_date),
                "passengers": request.passengers,
                "cabin_class": request.cabin_class.value,
                "search_hash": request.search_hash,
            },
            raw_records=records,
            raw_response_text=batch_json,
            checksum=checksum,
        )

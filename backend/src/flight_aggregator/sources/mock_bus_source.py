"""
Mock Intercity Bus Source adapter.
Generates realistic bus services, operators, boarding points, and fares.
"""

from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, List
from flight_aggregator.schemas.bus import BusSearchRequest


class MockBusSource:
    name: str = "MMT_BUS_MOCK_SOURCE"
    source_type: str = "MOCK"

    async def collect(self, request: BusSearchRequest) -> List[Dict[str, Any]]:
        dep_date = request.travel_date
        records = []

        bus_templates = [
            {
                "operator": "Zingbus Plus",
                "rating": 4.6,
                "service_no": f"ZB-{request.origin[:3]}-{request.destination[:3]}-01",
                "bus_type": "AC_SLEEPER",
                "dep_time": time(18, 30),
                "duration_mins": 840,  # 14 hours
                "base_fare": 1250.0,
                "seats": 18,
                "window": 6,
                "amenities": ["WiFi", "Water Bottle", "Charging Point", "Blanket"],
            },
            {
                "operator": "IntrCity SmartBus",
                "rating": 4.7,
                "service_no": f"IC-{request.origin[:3]}-{request.destination[:3]}-02",
                "bus_type": "AC_SLEEPER",
                "dep_time": time(20, 15),
                "duration_mins": 780,  # 13 hours
                "base_fare": 1450.0,
                "seats": 14,
                "window": 4,
                "amenities": ["Air Purifier", "Lounge Access", "WiFi", "Blanket"],
            },
            {
                "operator": "VRL Travels",
                "rating": 4.5,
                "service_no": f"VRL-{request.origin[:3]}-{request.destination[:3]}-03",
                "bus_type": "SEMI_SLEEPER",
                "dep_time": time(16, 00),
                "duration_mins": 900,  # 15 hours
                "base_fare": 950.0,
                "seats": 24,
                "window": 8,
                "amenities": ["Charging Point", "Reading Light", "Water Bottle"],
            },
            {
                "operator": "NueGo Electric",
                "rating": 4.8,
                "service_no": f"NG-{request.origin[:3]}-{request.destination[:3]}-04",
                "bus_type": "ELECTRIC_AC",
                "dep_time": time(7, 30),
                "duration_mins": 420,  # 7 hours
                "base_fare": 750.0,
                "seats": 28,
                "window": 10,
                "amenities": ["Zero Emission", "WiFi", "CCTV", "Charging Point"],
            },
        ]

        for b in bus_templates:
            dep_dt = datetime.combine(dep_date, b["dep_time"])
            arr_dt = dep_dt + timedelta(minutes=b["duration_mins"])
            tax = round(b["base_fare"] * 0.05, 2)

            records.append({
                "operator_name": b["operator"],
                "operator_rating": b["rating"],
                "service_number": b["service_no"],
                "origin_city": request.origin,
                "destination_city": request.destination,
                "bus_type": b["bus_type"],
                "departure_time": dep_dt.strftime("%Y-%m-%d %H:%M:%S"),
                "arrival_time": arr_dt.strftime("%Y-%m-%d %H:%M:%S"),
                "duration_minutes": b["duration_mins"],
                "amenities": b["amenities"],
                "boarding_points": [
                    {"name": f"{request.origin} Central Bus Terminal", "landmark": "Gate 2", "time": dep_dt.isoformat()},
                    {"name": f"{request.origin} Ring Road Junction", "landmark": "Near Metro", "time": (dep_dt + timedelta(minutes=45)).isoformat()},
                ],
                "dropping_points": [
                    {"name": f"{request.destination} City Express Highway", "landmark": "Toll Plaza", "time": arr_dt.isoformat()},
                    {"name": f"{request.destination} Central Intercity Stand", "landmark": "Platform 5", "time": (arr_dt + timedelta(minutes=30)).isoformat()},
                ],
                "fares": [
                    {
                        "fare_type": b["bus_type"],
                        "base_fare": b["base_fare"],
                        "taxes": tax,
                        "total_fare": b["base_fare"] + tax,
                        "seats_available": b["seats"],
                        "window_seats_available": b["window"],
                    }
                ],
            })

        return records

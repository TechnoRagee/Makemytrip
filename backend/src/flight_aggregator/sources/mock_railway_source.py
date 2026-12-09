"""
Mock Railway Source adapter for Indian Railways (IRCTC).
Generates realistic train schedules, fares, and availability.
"""

from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, List
from flight_aggregator.schemas.railway import TrainSearchRequest


class MockRailwaySource:
    name: str = "IRCTC_MOCK_SOURCE"
    source_type: str = "MOCK"

    async def collect(self, request: TrainSearchRequest) -> List[Dict[str, Any]]:
        dep_date = request.travel_date
        records = []

        train_templates = [
            {
                "number": "20902",
                "name": f"Vande Bharat Express",
                "type": "VANDE_BHARAT",
                "dep_time": time(6, 0),
                "duration_mins": 390,  # ~6.5 hours
                "distance_km": 500.0,
                "classes": [
                    {"class": "CC", "base": 1450.0, "avail": "AVAILABLE-64"},
                    {"class": "EC", "base": 2680.0, "avail": "AVAILABLE-18"},
                ],
            },
            {
                "number": "12952",
                "name": f"Rajdhani Express",
                "type": "RAJDHANI",
                "dep_time": time(16, 55),
                "duration_mins": 940,  # ~15.5 hours
                "distance_km": 1385.0,
                "classes": [
                    {"class": "3A", "base": 1850.0, "avail": "AVAILABLE-42"},
                    {"class": "2A", "base": 2720.0, "avail": "AVAILABLE-14"},
                    {"class": "1A", "base": 4450.0, "avail": "AVAILABLE-6"},
                ],
            },
            {
                "number": "12926",
                "name": f"Superfast Express",
                "type": "SUPERFAST",
                "dep_time": time(11, 20),
                "duration_mins": 1180,  # ~19.5 hours
                "distance_km": 1390.0,
                "classes": [
                    {"class": "2S", "base": 340.0, "avail": "AVAILABLE-110"},
                    {"class": "SL", "base": 630.0, "avail": "RAC-18"},
                    {"class": "3A", "base": 1580.0, "avail": "AVAILABLE-35"},
                    {"class": "2A", "base": 2290.0, "avail": "WL-8"},
                ],
            },
            {
                "number": "12248",
                "name": f"Yuva Express",
                "type": "EXPRESS",
                "dep_time": time(21, 30),
                "duration_mins": 1050,  # ~17.5 hours
                "distance_km": 1380.0,
                "classes": [
                    {"class": "CC", "base": 980.0, "avail": "AVAILABLE-45"},
                    {"class": "3A", "base": 1340.0, "avail": "AVAILABLE-28"},
                ],
            },
        ]

        for t in train_templates:
            dep_dt = datetime.combine(dep_date, t["dep_time"])
            arr_dt = dep_dt + timedelta(minutes=t["duration_mins"])

            fares = []
            for c in t["classes"]:
                base = c["base"]
                tax = round(base * 0.05, 2)  # 5% GST on AC rail
                fares.append({
                    "travel_class": c["class"],
                    "quota": request.quota or "GENERAL",
                    "base_fare": base,
                    "taxes": tax,
                    "total_fare": base + tax,
                    "availability_status": c["avail"],
                })

            records.append({
                "train_number": t["number"],
                "name": t["name"],
                "train_type": t["type"],
                "origin_station": request.origin,
                "destination_station": request.destination,
                "departure_time": dep_dt.strftime("%Y-%m-%d %H:%M:%S"),
                "arrival_time": arr_dt.strftime("%Y-%m-%d %H:%M:%S"),
                "duration_minutes": t["duration_mins"],
                "distance_km": t["distance_km"],
                "fares": fares,
            })

        return records

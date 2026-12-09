"""
Seed script to pre-populate database with reference airlines, airports, aircraft, and fare classes.
"""

import asyncio
from sqlalchemy import select
from flight_aggregator.core.database import AsyncSessionFactory, init_db
from flight_aggregator.core.logging import logger
from flight_aggregator.models.aviation import Airline, Airport, Aircraft, Route
from flight_aggregator.models.fare import FareClass
from flight_aggregator.models.search import DataSource
from flight_aggregator.models.railway import RailwayStation
from flight_aggregator.models.bus import BusOperator


AIRLINES_SEED = [
    {"iata_code": "6E", "icao_code": "IGO", "name": "IndiGo", "country": "India"},
    {"iata_code": "AI", "icao_code": "AIC", "name": "Air India", "country": "India"},
    {"iata_code": "SG", "icao_code": "SEJ", "name": "SpiceJet", "country": "India"},
    {"iata_code": "QP", "icao_code": "AKJ", "name": "Akasa Air", "country": "India"},
    {"iata_code": "IX", "icao_code": "AXB", "name": "Air India Express", "country": "India"},
    {"iata_code": "EK", "icao_code": "UAE", "name": "Emirates", "country": "United Arab Emirates"},
    {"iata_code": "BA", "icao_code": "BAW", "name": "British Airways", "country": "United Kingdom"},
    {"iata_code": "SQ", "icao_code": "SIA", "name": "Singapore Airlines", "country": "Singapore"},
]

AIRPORTS_SEED = [
    {"iata_code": "DEL", "icao_code": "VIDP", "name": "Indira Gandhi International Airport", "city": "Delhi", "country": "India", "timezone": "Asia/Kolkata", "latitude": 28.5562, "longitude": 77.1000},
    {"iata_code": "BOM", "icao_code": "VABB", "name": "Chhatrapati Shivaji Maharaj International Airport", "city": "Mumbai", "country": "India", "timezone": "Asia/Kolkata", "latitude": 19.0896, "longitude": 72.8656},
    {"iata_code": "BLR", "icao_code": "VOBL", "name": "Kempegowda International Airport", "city": "Bengaluru", "country": "India", "timezone": "Asia/Kolkata", "latitude": 13.1986, "longitude": 77.7066},
    {"iata_code": "MAA", "icao_code": "VOMM", "name": "Chennai International Airport", "city": "Chennai", "country": "India", "timezone": "Asia/Kolkata", "latitude": 12.9941, "longitude": 80.1709},
    {"iata_code": "HYD", "icao_code": "VOHS", "name": "Rajiv Gandhi International Airport", "city": "Hyderabad", "country": "India", "timezone": "Asia/Kolkata", "latitude": 17.2403, "longitude": 78.4294},
    {"iata_code": "CCU", "icao_code": "VECC", "name": "Netaji Subhash Chandra Bose International Airport", "city": "Kolkata", "country": "India", "timezone": "Asia/Kolkata", "latitude": 22.6547, "longitude": 88.4467},
    {"iata_code": "DXB", "icao_code": "OMDB", "name": "Dubai International Airport", "city": "Dubai", "country": "United Arab Emirates", "timezone": "Asia/Dubai", "latitude": 25.2532, "longitude": 55.3657},
    {"iata_code": "LHR", "icao_code": "EGLL", "name": "Heathrow Airport", "city": "London", "country": "United Kingdom", "timezone": "Europe/London", "latitude": 51.4700, "longitude": -0.4543},
    {"iata_code": "JFK", "icao_code": "KJFK", "name": "John F. Kennedy International Airport", "city": "New York", "country": "United States", "timezone": "America/New_York", "latitude": 40.6413, "longitude": -73.7781},
]

AIRCRAFT_SEED = [
    {"model": "Airbus A320neo", "manufacturer": "Airbus", "code": "32N"},
    {"model": "Airbus A321neo", "manufacturer": "Airbus", "code": "32Q"},
    {"model": "Boeing 737 MAX 8", "manufacturer": "Boeing", "code": "7M8"},
    {"model": "Boeing 787-8 Dreamliner", "manufacturer": "Boeing", "code": "788"},
    {"model": "Boeing 777-300ER", "manufacturer": "Boeing", "code": "77W"},
    {"model": "Airbus A350-900", "manufacturer": "Airbus", "code": "359"},
]

FARE_CLASSES_SEED = [
    {"code": "SAVER", "cabin_class": "ECONOMY", "name": "Economy Saver", "baggage_cabin": "7 kg", "baggage_checkin": "15 kg", "is_refundable": False},
    {"code": "FLEXI", "cabin_class": "ECONOMY", "name": "Economy Flexi Plus", "baggage_cabin": "7 kg", "baggage_checkin": "15 kg", "is_refundable": True},
    {"code": "PREMIUM_SAVER", "cabin_class": "PREMIUM_ECONOMY", "name": "Premium Economy Saver", "baggage_cabin": "10 kg", "baggage_checkin": "20 kg", "is_refundable": False},
    {"code": "BUSINESS_SAVER", "cabin_class": "BUSINESS", "name": "Business Saver", "baggage_cabin": "12 kg", "baggage_checkin": "30 kg", "is_refundable": True},
]

DATA_SOURCES_SEED = [
    {"name": "MOCK_FIXTURE_SOURCE", "source_type": "MOCK", "rate_limit_per_min": 1000, "confidence_score": 1.0},
    {"name": "MMT_PLAYWRIGHT_AUTHORIZED", "source_type": "SCRAPER", "rate_limit_per_min": 30, "confidence_score": 0.95},
    {"name": "AIR_INDIA_NDC", "source_type": "NDC_API", "rate_limit_per_min": 300, "confidence_score": 0.99},
    {"name": "MMT_RAILWAY_MOCK_SOURCE", "source_type": "MOCK", "rate_limit_per_min": 500, "confidence_score": 1.0},
    {"name": "MMT_BUS_MOCK_SOURCE", "source_type": "MOCK", "rate_limit_per_min": 500, "confidence_score": 1.0},
]

RAILWAY_STATIONS_SEED = [
    {"station_code": "NDLS", "name": "New Delhi Railway Station", "city": "Delhi", "state": "Delhi", "zone": "NR"},
    {"station_code": "MMCT", "name": "Mumbai Central", "city": "Mumbai", "state": "Maharashtra", "zone": "WR"},
    {"station_code": "SBC", "name": "KSR Bengaluru City Junction", "city": "Bengaluru", "state": "Karnataka", "zone": "SWR"},
    {"station_code": "MAS", "name": "MGR Chennai Central", "city": "Chennai", "state": "Tamil Nadu", "zone": "SR"},
    {"station_code": "HWH", "name": "Howrah Junction", "city": "Kolkata", "state": "West Bengal", "zone": "ER"},
    {"station_code": "JP", "name": "Jaipur Junction", "city": "Jaipur", "state": "Rajasthan", "zone": "NWR"},
    {"station_code": "CDG", "name": "Chandigarh Junction", "city": "Chandigarh", "state": "Chandigarh", "zone": "NR"},
    {"station_code": "PUNE", "name": "Pune Junction", "city": "Pune", "state": "Maharashtra", "zone": "CR"},
    {"station_code": "HYB", "name": "Hyderabad Deccan", "city": "Hyderabad", "state": "Telangana", "zone": "SCR"},
]

BUS_OPERATORS_SEED = [
    {"name": "Zingbus Plus", "rating": 4.6, "logo_url": "/static/operators/zingbus.png"},
    {"name": "IntrCity SmartBus", "rating": 4.7, "logo_url": "/static/operators/intrcity.png"},
    {"name": "VRL Travels", "rating": 4.5, "logo_url": "/static/operators/vrl.png"},
    {"name": "NueGo Electric", "rating": 4.8, "logo_url": "/static/operators/nuego.png"},
    {"name": "SRS Travels", "rating": 4.2, "logo_url": "/static/operators/srs.png"},
    {"name": "Orange Tours", "rating": 4.4, "logo_url": "/static/operators/orange.png"},
]


async def seed():
    logger.info("Initializing database schema...")
    await init_db()

    async with AsyncSessionFactory() as session:
        # Seed Airlines
        for a in AIRLINES_SEED:
            exists = (await session.execute(select(Airline).where(Airline.iata_code == a["iata_code"]))).scalar_one_or_none()
            if not exists:
                session.add(Airline(**a))

        # Seed Airports
        for ap in AIRPORTS_SEED:
            exists = (await session.execute(select(Airport).where(Airport.iata_code == ap["iata_code"]))).scalar_one_or_none()
            if not exists:
                session.add(Airport(**ap))

        # Seed Aircraft
        for ac in AIRCRAFT_SEED:
            exists = (await session.execute(select(Aircraft).where(Aircraft.code == ac["code"]))).scalar_one_or_none()
            if not exists:
                session.add(Aircraft(**ac))

        # Seed Fare Classes
        for fc in FARE_CLASSES_SEED:
            exists = (await session.execute(select(FareClass).where(FareClass.code == fc["code"]))).scalar_one_or_none()
            if not exists:
                session.add(FareClass(**fc))

        # Seed Data Sources
        for ds in DATA_SOURCES_SEED:
            exists = (await session.execute(select(DataSource).where(DataSource.name == ds["name"]))).scalar_one_or_none()
            if not exists:
                session.add(DataSource(**ds))

        # Seed Railway Stations
        for rs in RAILWAY_STATIONS_SEED:
            exists = (await session.execute(select(RailwayStation).where(RailwayStation.station_code == rs["station_code"]))).scalar_one_or_none()
            if not exists:
                session.add(RailwayStation(**rs))

        # Seed Bus Operators
        for bo in BUS_OPERATORS_SEED:
            exists = (await session.execute(select(BusOperator).where(BusOperator.name == bo["name"]))).scalar_one_or_none()
            if not exists:
                session.add(BusOperator(**bo))

        await session.commit()
        logger.info("Seed data successfully populated!")


if __name__ == "__main__":
    asyncio.run(seed())

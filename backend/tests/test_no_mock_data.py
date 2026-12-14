"""
No generated (mock) data outside tests/demos.

All collection sources are mock-backed and the railway "live fares" used to be computed by a
formula. With MOCK_DATA_ENABLED off (the default), nothing generates or writes synthetic
flights/trains/buses/fares, the railway fare API returns no fares, and the pages say
"Fare unavailable". (The suite itself runs with MOCK_DATA_ENABLED=true, see conftest.py, so
each test here switches it off explicitly.)
"""
import importlib
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

sys.path.insert(0, str(Path(__file__).parent))
from test_phase5_fixes import CITY, pytest_bus_routes  # noqa: E402,F401  (fixture)


@pytest.fixture
def no_mock(monkeypatch):
    from flight_aggregator.core.config import settings
    monkeypatch.setattr(settings, "MOCK_DATA_ENABLED", False)
    return settings


def _boom(*a, **k):
    raise AssertionError("mock data generation must not run")


def test_mock_data_is_off_by_default(monkeypatch):
    from flight_aggregator.core.config import Settings
    monkeypatch.delenv("MOCK_DATA_ENABLED", raising=False)
    assert Settings(_env_file=None).MOCK_DATA_ENABLED is False


@pytest.mark.asyncio
async def test_flight_search_does_not_enqueue_mock_collection(db_session, no_mock, monkeypatch):
    from flight_aggregator.schemas.search import FlightSearchRequest
    from flight_aggregator.services import flight_service
    monkeypatch.setattr(flight_service, "get_job_queue", _boom)
    req = FlightSearchRequest(origin="IXZ", destination="SHL", departure_date=date.today() + timedelta(days=200))
    res = await flight_service.FlightService.search(db_session, req)
    assert res.flights == []


@pytest.mark.asyncio
async def test_train_and_bus_search_do_not_generate_rows(db_session, no_mock, monkeypatch):
    from flight_aggregator.models.bus import BusService as BusRow
    from flight_aggregator.models.railway import TrainSchedule
    from flight_aggregator.schemas.bus import BusSearchRequest
    from flight_aggregator.schemas.railway import TrainSearchRequest
    from flight_aggregator.services.bus_service import BusService
    from flight_aggregator.services.train_service import TrainService
    from flight_aggregator.sources.mock_bus_source import MockBusSource
    from flight_aggregator.sources.mock_railway_source import MockRailwaySource

    monkeypatch.setattr(MockRailwaySource, "collect", _boom)
    monkeypatch.setattr(MockBusSource, "collect", _boom)
    before = [(await db_session.execute(select(func.count()).select_from(m))).scalar() for m in (TrainSchedule, BusRow)]
    day = date.today() + timedelta(days=201)
    tr = await TrainService.search(db_session, TrainSearchRequest(origin="HWH", destination="PURI", travel_date=day))
    br = await BusService.search(db_session, BusSearchRequest(origin="Nowherepur", destination="Elsewhere", travel_date=day))
    after = [(await db_session.execute(select(func.count()).select_from(m))).scalar() for m in (TrainSchedule, BusRow)]
    assert tr.trains == [] and br.buses == []
    assert after == before


@pytest.mark.asyncio
async def test_job_queue_refuses_collection(no_mock):
    from flight_aggregator.schemas.search import FlightSearchRequest
    from flight_aggregator.workers.async_queue import AsyncIOJobQueue

    q = AsyncIOJobQueue(concurrency=1, session_factory=_boom)
    req = FlightSearchRequest(origin="DEL", destination="BOM", departure_date=date.today() + timedelta(days=30))
    with pytest.raises(RuntimeError, match="MOCK_DATA_ENABLED is false"):
        await q._process_job("pytest-no-mock", req, "mock")


@pytest.mark.asyncio
async def test_fare_refresher_and_admin_refresh_are_skipped(no_mock, monkeypatch):
    from fastapi import BackgroundTasks
    from flight_aggregator.api.routers import admin as admin_router
    from flight_aggregator.services.audit_service import AuditService
    from flight_aggregator.services.refresher_service import FareRefresherService

    res = await FareRefresherService.refresh_all_routes()
    assert res["status"] == "skipped"
    FareRefresherService._background_task = None
    monkeypatch.setattr(FareRefresherService, "_scheduler_loop", _boom)
    monkeypatch.setattr(admin_router.settings, "SCHEDULER_ENABLED", True, raising=False)
    FareRefresherService.start_background_loop()
    assert FareRefresherService._background_task is None

    monkeypatch.setattr(AuditService, "log_event", staticmethod(lambda **kw: None))
    bt = BackgroundTasks()
    out = await admin_router.trigger_refresh(bt, days_ahead=3, run_in_background=True,
                                             admin_user={"id": 1, "username": "pytest", "role": "admin"})
    assert out["status"] == "skipped" and bt.tasks == []


def test_fare_engine_removed():
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("flight_aggregator.services.railway_fare_engine")


@pytest.mark.asyncio
@pytest.mark.parametrize("params", [
    {"origin": "NDLS", "destination": "MMCT", "travel_date": "2026-12-20", "quota": "TATKAL"},
    {"trainno": "12951", "origin": "MMCT", "destination": "NDLS", "travel_date": "2026-12-10"},
])
async def test_live_fares_api_returns_no_computed_fares_and_writes_nothing(client, db_session, params):
    from flight_aggregator.models.railway import TrainSchedule
    before = (await db_session.execute(select(func.count()).select_from(TrainSchedule))).scalar()
    r = await client.get("/api/railway-timetable/live-fares", params=params)
    assert r.status_code == 200
    data = r.json()
    assert data["total_trains"] > 0 and data["fare_source"] is None
    for t in data["trains"].values():
        assert t["fares"] == [] and t["starting_fare"] is None
        assert t["season_tag"] is None and t["primary_availability"] is None
        assert "surge_multiplier" not in t
    await db_session.rollback()
    after = (await db_session.execute(select(func.count()).select_from(TrainSchedule))).scalar()
    assert after == before


@pytest.mark.asyncio
async def test_railway_pages_make_no_live_irctc_claims(client):
    for path in ("/railway-timetable/12951.html", "/railway-timetable/trains-from-new-delhi-to-mumbai-central.html"):
        r = await client.get(path, follow_redirects=True)
        assert r.status_code == 200
        for claim in ("Live Class Availability", "Instant IRCTC Booking", "Real-time berth telemetry",
                      "LIVE RAIL API", "LIVE API SYNC", "live IRCTC fares", "real-time IRCTC availability"):
            assert claim not in r.text, (path, claim)


def test_bus_route_without_operator_data_gets_no_invented_telemetry(pytest_bus_routes):
    from flight_aggregator.services.dtc_bus_service import DTCBusService
    d = DTCBusService.get_route_details("PYQ 7", city=CITY)
    assert d is not None and d["telemetry"] is None


@pytest.mark.asyncio
async def test_bus_route_page_without_operator_data_says_not_published(client, pytest_bus_routes):
    from flight_aggregator.services.dtc_bus_service import DTCBusService
    # render a real route page whose route has no telemetry
    tele = DTCBusService._get_telemetry_cache()
    routes = DTCBusService.get_all_routes("Delhi")
    slug = next(r["slug"] for r in routes
                if f"Delhi::{r['bus_no'].upper()}" not in tele and f"Delhi::{r['slug']}" not in tele)
    r = await client.get(f"/dtc-bus-route/route-for-{slug}.html", follow_redirects=True)
    assert r.status_code == 200
    assert "Fare unavailable" in r.text and "Timings not published" in r.text
    assert "₹5 to ₹25" not in r.text and "Central Depot" not in r.text

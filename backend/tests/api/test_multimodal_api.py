"""
Tests for Multi-Modal Travel: Railway, Bus, and Cross-Modal Trip Comparison APIs.
"""

import pytest
from httpx import AsyncClient
from flight_aggregator.services.location_resolver import SmartLocationResolver


def test_smart_location_resolver():
    """Verify SmartLocationResolver maps cities and codes across all three travel modes."""
    # City name resolution
    delhi = SmartLocationResolver.resolve("Delhi")
    assert delhi.city == "Delhi"
    assert delhi.airport_code == "DEL"
    assert delhi.station_code == "NDLS"

    # Airport code resolution
    bom = SmartLocationResolver.resolve("BOM")
    assert bom.city == "Mumbai"
    assert bom.airport_code == "BOM"
    assert bom.station_code == "MMCT"

    # Station code resolution
    sbc = SmartLocationResolver.resolve("SBC")
    assert sbc.city == "Bengaluru"
    assert sbc.airport_code == "BLR"
    assert sbc.station_code == "SBC"

    # Mixed-case & whitespace handling
    hyd = SmartLocationResolver.resolve("  hyderabad  ")
    assert hyd.city == "Hyderabad"
    assert hyd.airport_code == "HYD"
    assert hyd.station_code == "HYB"


@pytest.mark.asyncio
async def test_stations_endpoint(client: AsyncClient, auth_headers: dict):
    """Test /stations endpoint returns pre-seeded railway stations."""
    res = await client.get("/stations", headers=auth_headers)
    assert res.status_code == 200
    data = res.json()
    assert data["total"] > 0
    assert len(data["items"]) > 0

    # Search filter
    res_search = await client.get("/stations?query=Delhi", headers=auth_headers)
    assert res_search.status_code == 200
    search_data = res_search.json()
    assert any(st["station_code"] == "NDLS" for st in search_data["items"])


@pytest.mark.asyncio
async def test_bus_operators_endpoint(client: AsyncClient, auth_headers: dict):
    """Test /bus-operators endpoint returns registered bus operators."""
    res = await client.get("/bus-operators", headers=auth_headers)
    assert res.status_code == 200
    data = res.json()
    assert data["total"] > 0
    assert any("Zingbus" in op["name"] for op in data["items"])


@pytest.mark.asyncio
async def test_train_search_and_class_filter(client: AsyncClient, auth_headers: dict):
    """Test train search by station code and city name with class filters."""
    # 1. Search with station codes
    res = await client.get(
        "/trains/search?origin=NDLS&destination=MMCT&travel_date=2026-10-20",
        headers=auth_headers,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["total_trains"] > 0
    assert len(data["trains"]) > 0

    first_train = data["trains"][0]
    assert "train_number" in first_train
    assert "name" in first_train
    assert len(first_train["fares"]) > 0

    # 2. Search using city name (Smart Location Resolution)
    res_city = await client.get(
        "/trains/search?origin=Delhi&destination=Mumbai&travel_date=2026-10-20",
        headers=auth_headers,
    )
    assert res_city.status_code == 200
    assert res_city.json()["total_trains"] > 0

    # 3. Filter by class
    res_class = await client.get(
        "/trains/search?origin=NDLS&destination=MMCT&travel_date=2026-10-20&travel_class=3A",
        headers=auth_headers,
    )
    assert res_class.status_code == 200
    for train in res_class.json()["trains"]:
        for fare in train["fares"]:
            assert fare["travel_class"] == "3A"


@pytest.mark.asyncio
async def test_bus_search_and_type_filter(client: AsyncClient, auth_headers: dict):
    """Test bus search with boarding points and bus_type filter."""
    res = await client.get(
        "/buses/search?origin=Delhi&destination=Mumbai&travel_date=2026-10-20",
        headers=auth_headers,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["total_buses"] > 0
    assert len(data["buses"]) > 0

    first_bus = data["buses"][0]
    assert "service_number" in first_bus
    assert "operator" in first_bus
    assert len(first_bus["boarding_points"]) > 0
    assert len(first_bus["fares"]) > 0

    # Filter by bus type
    res_filtered = await client.get(
        "/buses/search?origin=Delhi&destination=Mumbai&travel_date=2026-10-20&bus_type=AC_SLEEPER",
        headers=auth_headers,
    )
    assert res_filtered.status_code == 200
    for bus in res_filtered.json()["buses"]:
        assert bus["bus_type"] == "AC_SLEEPER"


@pytest.mark.asyncio
async def test_multimodal_trips_search(client: AsyncClient, auth_headers: dict):
    """Test unified cross-modal comparison of Flights, Trains, and Buses side-by-side."""
    # 1. Search trips sorted by price (default)
    res = await client.get(
        "/trips/search?origin=Delhi&destination=Mumbai&travel_date=2026-10-20&sort_by=price",
        headers=auth_headers,
    )
    assert res.status_code == 200
    data = res.json()

    assert data["origin"] == "Delhi"
    assert data["destination"] == "Mumbai"
    assert "summary" in data
    summary = data["summary"]

    # Verify cross-modal breakdown
    assert summary["total_options_found"] > 0
    assert summary["breakdown_by_mode"]["FLIGHT"] > 0
    assert summary["breakdown_by_mode"]["TRAIN"] > 0
    assert summary["breakdown_by_mode"]["BUS"] > 0

    # Verify best-value badges
    assert summary["cheapest_mode"] in ("FLIGHT", "TRAIN", "BUS")
    assert summary["cheapest_price"] > 0
    assert summary["fastest_mode"] == "FLIGHT"
    assert summary["fastest_duration_minutes"] > 0

    # Verify ranked options list has all 3 travel modes
    options = data["ranked_options"]
    assert len(options) == summary["total_options_found"]
    modes_found = {opt["mode"] for opt in options}
    assert "FLIGHT" in modes_found
    assert "TRAIN" in modes_found
    assert "BUS" in modes_found

    # Verify price ascending sort order
    prices = [opt["starting_price"] for opt in options]
    assert prices == sorted(prices)

    # 2. Search trips sorted by duration (fastest first)
    res_dur = await client.get(
        "/trips/search?origin=Delhi&destination=Mumbai&travel_date=2026-10-20&sort_by=duration",
        headers=auth_headers,
    )
    assert res_dur.status_code == 200
    dur_data = res_dur.json()
    dur_options = dur_data["ranked_options"]
    assert dur_options[0]["mode"] == "FLIGHT"  # Flight must be fastest
    durations = [opt["duration_minutes"] for opt in dur_options]
    assert durations == sorted(durations)

"""
Tests for Intracity Metropolitan Bus transit networks, fleet counters, and telemetry APIs.
"""

import pytest
from httpx import AsyncClient
from flight_aggregator.sources.intracity_bus_extractor import IntracityBusExtractor


def test_extractor_dataset_integrity():
    """Verify IntracityBusExtractor produces non-empty datasets with bus counts for all 4 metros."""
    cities = IntracityBusExtractor.get_city_summaries()
    assert len(cities) == 4
    metro_names = {c["city_name"] for c in cities}
    assert metro_names == {"Delhi", "Mumbai", "Bengaluru", "Chennai"}

    for c in cities:
        assert c["total_active_fleet"] > 1000
        assert c["electric_buses_count"] > 100
        assert c["daily_ridership_lakhs"] > 10.0

    routes = IntracityBusExtractor.get_all_routes()
    assert len(routes) >= 130
    delhi_routes = [r for r in routes if r["city"] == "Delhi"]
    assert len(delhi_routes) >= 120, f"Expected 120+ Delhi routes, got {len(delhi_routes)}"

    # Explicit check for Delhi Route 883 requested by user
    route_883 = next((r for r in routes if r["route_number"] == "883"), None)
    assert route_883 is not None, "Route 883 must exist in dataset"
    assert "Uttam Nagar" in route_883["origin_terminal"]
    assert "Kashmiri Gate" in route_883["destination_terminal"]
    assert "Keshopur" in route_883["depot_name"]
    assert route_883["reverse_direction"] is not None
    assert route_883["ac_fare_min"] == 10.0
    assert route_883["non_ac_fare_min"] == 5.0
    assert route_883["departure_slots"] is not None
    assert route_883["total_daily_trips"] > 100

    # Explicit check for legendary Delhi Route 724, 763, RL-77
    route_724 = next((r for r in routes if r["route_number"] == "724"), None)
    assert route_724 is not None, "Route 724 must exist in dataset"
    assert "Uttam Nagar" in route_724["origin_terminal"]
    assert "Nehru Place" in route_724["destination_terminal"]

    route_rl77 = next((r for r in routes if r["route_number"] == "RL-77"), None)
    assert route_rl77 is not None, "Route RL-77 must exist in dataset"
    assert "Dwarka" in route_rl77["origin_terminal"]
    assert "New Delhi" in route_rl77["destination_terminal"]

    for r in routes:
        assert r["route_number"]
        assert r["origin_terminal"]
        assert r["destination_terminal"]
        assert r["bus_count"] > 0, f"Route {r['route_number']} must have positive bus_count"
        assert len(r["major_stops"]) >= 3
        assert r["distance_km"] > 0
        assert r["frequency_minutes"] > 0
        assert r["depot_name"] is not None
        assert r["reverse_direction"] is not None


@pytest.mark.asyncio
async def test_get_metropolitan_cities_api(client: AsyncClient):
    """Test /buses/intracity/cities endpoint."""
    res = await client.get("/buses/intracity/cities")
    assert res.status_code == 200
    cities = res.json()
    assert len(cities) == 4
    names = [c["city_name"] for c in cities]
    assert "Delhi" in names
    assert "Mumbai" in names
    assert "Bengaluru" in names
    assert "Chennai" in names

    delhi = next(c for c in cities if c["city_name"] == "Delhi")
    assert "DTC" in delhi["primary_operator"]
    assert delhi["total_active_fleet"] >= 7000


@pytest.mark.asyncio
async def test_get_intracity_routes_api(client: AsyncClient):
    """Test /buses/intracity/routes endpoint and filtering."""
    # 1. Fetch all
    res = await client.get("/buses/intracity/routes?page=1&page_size=50")
    assert res.status_code == 200
    data = res.json()
    assert data["total"] >= 25
    assert len(data["items"]) >= 25

    first_route = data["items"][0]
    assert first_route["bus_count"] > 0
    route_id = first_route["id"]

    # 2. Filter by City
    res_blr = await client.get("/buses/intracity/routes?city=Bengaluru")
    assert res_blr.status_code == 200
    blr_data = res_blr.json()
    assert blr_data["total"] >= 4
    for r in blr_data["items"]:
        assert r["city"] == "Bengaluru"
        assert "BMTC" in r["operator"]

    # 2b. Test search for Route 883 requested by user
    res_883 = await client.get("/buses/intracity/routes?search=883")
    assert res_883.status_code == 200
    d_883 = res_883.json()
    assert d_883["total"] >= 1
    found_883 = next(r for r in d_883["items"] if r["route_number"] == "883")
    assert found_883["city"] == "Delhi"
    assert "Keshopur" in found_883["depot_name"]
    assert found_883["ac_fare_min"] == 10.0
    assert found_883["non_ac_fare_min"] == 5.0

    # 3. Filter by Airport Express
    res_airport = await client.get("/buses/intracity/routes?is_airport=true")
    assert res_airport.status_code == 200
    airport_data = res_airport.json()
    assert airport_data["total"] > 0
    for r in airport_data["items"]:
        stops_and_terms = f"{r['origin_terminal']} {r['destination_terminal']} {r['major_stops']} {r['route_number']}"
        assert "Airport" in stops_and_terms or "KIA" in stops_and_terms

    # 4. Search text
    res_search = await client.get("/buses/intracity/routes?search=Connaught")
    assert res_search.status_code == 200
    search_data = res_search.json()
    assert search_data["total"] > 0

    # 5. Fetch single route by ID
    res_single = await client.get(f"/buses/intracity/routes/{route_id}")
    assert res_single.status_code == 200
    single_data = res_single.json()
    assert single_data["id"] == route_id
    assert single_data["route_number"] == first_route["route_number"]


@pytest.mark.asyncio
async def test_download_dataset_endpoints(client: AsyncClient):
    """Test JSON and CSV download endpoints."""
    # JSON download
    res_json = await client.get("/buses/intracity/download/json")
    assert res_json.status_code == 200
    assert "application/json" in res_json.headers.get("content-type", "")

    # CSV download
    res_csv = await client.get("/buses/intracity/download/csv")
    assert res_csv.status_code == 200
    assert "text/csv" in res_csv.headers.get("content-type", "")

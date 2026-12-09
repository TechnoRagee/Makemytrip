"""
Comprehensive API endpoints test suite.
"""

from datetime import date
import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_check(client: AsyncClient):
    res = await client.get("/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] in ("healthy", "degraded")
    assert "components" in data


@pytest.mark.asyncio
async def test_metrics_requires_admin_auth(client: AsyncClient, auth_headers: dict):
    res = await client.get("/metrics")
    assert res.status_code == 401
    res_key = await client.get("/metrics", headers=auth_headers)
    assert res_key.status_code == 401


@pytest.mark.asyncio
async def test_auth_rejection_without_key(client: AsyncClient):
    # Should reject request without auth header
    res = await client.get("/flights/search?origin=DEL&destination=BOM&departure_date=2026-10-15")
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_airlines_and_airports_endpoints(client: AsyncClient, auth_headers: dict):
    # Airlines
    res_al = await client.get("/airlines", headers=auth_headers)
    assert res_al.status_code == 200
    assert len(res_al.json()["items"]) > 0

    # Airports
    res_ap = await client.get("/airports", headers=auth_headers)
    assert res_ap.status_code == 200
    assert len(res_ap.json()["items"]) > 0


@pytest.mark.asyncio
async def test_flight_search_and_cache(client: AsyncClient, auth_headers: dict):
    # First search: triggers worker collection and caches results
    query = "/flights/search?origin=DEL&destination=BOM&departure_date=2026-10-25&cabin_class=ECONOMY"
    res1 = await client.get(query, headers=auth_headers)
    assert res1.status_code == 200
    data1 = res1.json()
    assert len(data1["flights"]) > 0
    assert data1["metadata"]["total_results"] > 0
    first_flight = data1["flights"][0]
    flight_id = first_flight["id"]

    # Second search: must be served from cache (cached == True)
    res2 = await client.get(query, headers=auth_headers)
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["metadata"]["cached"] is True
    assert len(data2["flights"]) == len(data1["flights"])

    # Test single flight details
    res_detail = await client.get(f"/flights/{flight_id}", headers=auth_headers)
    assert res_detail.status_code == 200
    assert res_detail.json()["id"] == flight_id


@pytest.mark.asyncio
async def test_flight_search_with_null_string_params(client: AsyncClient, auth_headers: dict):
    # Query with 'NULL' for optional parameters (common in Swagger UI or uninitialized forms)
    query = "/flights/search?origin=DEL&destination=BOM&departure_date=2026-10-25&max_price=NULL&max_stops=null&return_date="
    res = await client.get(query, headers=auth_headers)
    assert res.status_code == 200
    assert len(res.json()["flights"]) > 0


@pytest.mark.asyncio
async def test_fares_and_search_history(client: AsyncClient, auth_headers: dict):
    # Fares for a known flight number
    res_fares = await client.get("/fares?flight_number=6E-100", headers=auth_headers)
    assert res_fares.status_code == 200
    assert "history" in res_fares.json()

    # Search history requires admin authorization (API key rejected)
    res_hist = await client.get("/search-history", headers=auth_headers)
    assert res_hist.status_code == 401

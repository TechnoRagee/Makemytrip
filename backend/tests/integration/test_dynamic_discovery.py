"""
Test dynamic discovery: exploring a new route automatically adds new airports to the database.
"""

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_dynamic_airport_discovery_on_new_route(client: AsyncClient, auth_headers: dict):
    # Search a route with Jaipur (JAI) and Chandigarh (IXC)
    search_url = "/flights/search?origin=JAI&destination=IXC&departure_date=2026-11-10"
    res_search = await client.get(search_url, headers=auth_headers)
    assert res_search.status_code == 200
    assert len(res_search.json()["flights"]) > 0

    # Verify Jaipur (JAI) was dynamically registered in the database catalog
    res_jai = await client.get("/airports?query=Jaipur", headers=auth_headers)
    assert res_jai.status_code == 200
    assert res_jai.json()["total"] >= 1
    assert any(a["iata_code"] == "JAI" for a in res_jai.json()["items"])

    # Verify Chandigarh (IXC) was dynamically registered in the database catalog
    res_ixc = await client.get("/airports?query=Chandigarh", headers=auth_headers)
    assert res_ixc.status_code == 200
    assert res_ixc.json()["total"] >= 1
    assert any(a["iata_code"] == "IXC" for a in res_ixc.json()["items"])

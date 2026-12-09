"""
Tests for Scheduled Fare Refresher Service and Admin endpoints.
"""

import pytest
from httpx import AsyncClient
from flight_aggregator.services.refresher_service import FareRefresherService


@pytest.mark.asyncio
async def test_scheduler_status_endpoint(client: AsyncClient, auth_headers: dict):
    from flight_aggregator.api.app import app
    from flight_aggregator.api.dependencies import require_admin_user

    # Unauthenticated / non-admin API key must be rejected (401)
    res_unauth = await client.get("/admin/scheduler-status", headers=auth_headers)
    assert res_unauth.status_code == 401

    app.dependency_overrides[require_admin_user] = lambda: {"id": 999, "username": "test_admin", "role": "admin"}
    try:
        res = await client.get("/admin/scheduler-status")
        assert res.status_code == 200
        data = res.json()
        assert "scheduler_enabled" in data
        assert "monitored_routes" in data
        assert len(data["monitored_routes"]) > 0
        assert "total_historical_fares_recorded" in data
    finally:
        app.dependency_overrides.pop(require_admin_user, None)


@pytest.mark.asyncio
async def test_trigger_fare_refresh_service(init_test_database):
    # Directly test the service against isolated test DB with 1 day ahead for speed
    stats = await FareRefresherService.refresh_all_routes(days_ahead=1)
    assert stats is not None
    assert "routes_monitored" in stats
    assert stats["successful_updates"] > 0
    assert stats["failed_updates"] == 0


@pytest.mark.asyncio
async def test_trigger_fare_refresh_api(client: AsyncClient, auth_headers: dict):
    from flight_aggregator.api.app import app
    from flight_aggregator.api.dependencies import require_admin_user

    res_unauth = await client.post("/admin/refresh-fares?days_ahead=1&run_in_background=true", headers=auth_headers)
    assert res_unauth.status_code == 401

    app.dependency_overrides[require_admin_user] = lambda: {"id": 999, "username": "test_admin", "role": "admin"}
    try:
        res = await client.post("/admin/refresh-fares?days_ahead=1&run_in_background=true")
        assert res.status_code == 200
        assert res.json()["status"] == "triggered"
    finally:
        app.dependency_overrides.pop(require_admin_user, None)

"""
Cache layer: serialisation, single flight, memory limit, invalidation, the clear command, and
flight pages that no longer write to the database.

Tests using the `backend` fixture run against MemoryCache and real Redis. Redis cases are skipped when no
Redis answers at the test REDIS_URL; set REQUIRE_REDIS=1 to fail instead.
"""

import asyncio
import importlib.util
import json
import os
import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
import pytest_asyncio
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder

import flight_aggregator.cache as cache_mod
from flight_aggregator.cache import serialization
from flight_aggregator.cache.memory_cache import MemoryCache
from flight_aggregator.cache.redis_cache import GENERATION_KEY, RedisCache
from flight_aggregator.core.config import settings
from flight_aggregator.core.db_helper import MySQLCursorWrapper, get_db_connection

ROOT = Path(__file__).resolve().parents[2]

SAMPLE = {
    "rating": Decimal("4.5"), "whole": Decimal("7"), "lat": Decimal("26.9124000"), "none": None,
    "created": datetime(2026, 12, 15, 10, 30, 5), "aware": datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc),
    "day": date(2026, 12, 15), "at": time(6, 5), "span": timedelta(minutes=90),
    "id": uuid.UUID(int=5), "text": "दिल्ली \"q\"", "nested": [{"d": Decimal("0.10")}],
}


@pytest_asyncio.fixture(params=["memory", "redis"])
async def backend(request, monkeypatch):
    """The process-wide cache, replaced by an empty one of each kind."""
    if request.param == "memory":
        cache = MemoryCache()
    else:
        cache = RedisCache(settings.REDIS_URL)  # conftest guarantees this is the test DB index
        if not await cache.health_check():
            if os.getenv("REQUIRE_REDIS"):
                pytest.fail("Redis required but not reachable for tests")
            pytest.skip("Redis not reachable")
        await (await cache._get_client()).flushdb()
    monkeypatch.setattr(cache_mod, "_cache_instance", cache)
    yield cache
    if isinstance(cache, RedisCache):
        # An unclosed socket collected later in a worker thread can break the Windows event loop
        await (await cache._get_client(even_if_paused=True)).aclose()


@pytest.fixture
def queries(monkeypatch):
    """Every SQL statement sent through the sync MySQL helper."""
    seen = []
    original = MySQLCursorWrapper.execute

    def _record(self, query, params=None):
        seen.append(" ".join(query.split()))
        return original(self, query, params)

    monkeypatch.setattr(MySQLCursorWrapper, "execute", _record)
    return seen


def _render(value) -> bytes:
    return JSONResponse(jsonable_encoder(value)).body


# --------------------------------------------------------------------------- #
# Serialisation
# --------------------------------------------------------------------------- #
def test_cached_value_renders_exactly_like_the_original():
    assert _render(serialization.loads(serialization.dumps(SAMPLE))) == _render(SAMPLE)


def test_plain_json_is_encoded_as_before():
    plain = {"a": [1, 2.5, "x", None, True], "b": {"c": "é"}}
    assert serialization.dumps(plain) == json.dumps(plain)


def test_unknown_objects_are_refused():
    with pytest.raises(TypeError):
        serialization.dumps({"x": object()})


async def test_backend_round_trip(backend):
    await backend.set("hotels:t", SAMPLE, ttl_seconds=60)
    assert _render(await backend.get("hotels:t")) == _render(SAMPLE)


# --------------------------------------------------------------------------- #
# get_or_load
# --------------------------------------------------------------------------- #
async def test_concurrent_requests_share_one_load(backend):
    calls = []

    async def loader():
        calls.append(1)
        await asyncio.sleep(0.05)
        return SAMPLE

    results = await asyncio.gather(*[cache_mod.get_or_load("hotels:sf", 60, loader) for _ in range(25)])
    later = await cache_mod.get_or_load("hotels:sf", 60, loader)
    assert len(calls) == 1
    assert {_render(r) for r in results + [later]} == {_render(SAMPLE)}


async def test_errors_reach_every_caller_and_are_not_cached(backend):
    calls = []

    async def failing():
        calls.append(1)
        await asyncio.sleep(0.02)
        raise LookupError("no such city")

    results = await asyncio.gather(
        *[cache_mod.get_or_load("hotels:err", 60, failing) for _ in range(5)], return_exceptions=True
    )
    assert [type(r) for r in results] == [LookupError] * 5 and len(calls) == 1

    async def working():
        return {"ok": True}

    assert await cache_mod.get_or_load("hotels:err", 60, working) == {"ok": True}


async def test_empty_result_is_cached_but_none_is_not(backend):
    async def empty():
        return []

    async def nothing():
        return None

    await cache_mod.get_or_load("hotels:empty", 60, empty)
    assert await backend.get("hotels:empty") == []
    assert await cache_mod.get_or_load("hotels:none", 60, nothing) is None
    assert not await backend.exists("hotels:none")


async def test_cancelled_caller_does_not_cancel_the_others(backend):
    async def loader():
        await asyncio.sleep(0.05)
        return {"ok": True}

    first = asyncio.create_task(cache_mod.get_or_load("hotels:c", 60, loader))
    await asyncio.sleep(0.01)
    second = asyncio.create_task(cache_mod.get_or_load("hotels:c", 60, loader))
    await asyncio.sleep(0.01)
    first.cancel()
    assert await second == {"ok": True}


async def test_data_loaded_before_an_invalidation_is_not_stored(backend):
    started, release = asyncio.Event(), asyncio.Event()

    async def slow_loader():
        started.set()
        await release.wait()
        return {"version": "old"}

    task = asyncio.create_task(cache_mod.get_or_load("hotels:race", 60, slow_loader))
    await started.wait()
    await backend.delete_pattern("hotels:*")
    release.set()
    assert await task == {"version": "old"}
    assert await backend.get("hotels:race") is None


async def test_pages_still_load_when_redis_is_down(monkeypatch):
    monkeypatch.setattr(cache_mod, "_cache_instance", RedisCache("redis://127.0.0.1:1/15"))

    async def loader():
        return {"ok": Decimal("1.5")}

    assert await cache_mod.get_or_load("hotels:down", 60, loader) == {"ok": 1.5}


# --------------------------------------------------------------------------- #
# In-memory limit
# --------------------------------------------------------------------------- #
async def test_memory_limit_evicts_least_recently_used():
    cache = MemoryCache(max_bytes=5000)
    for name in ("a", "b", "c"):
        await cache.set(name, name * 1000)
    await cache.get("a")  # now b is the oldest
    await cache.set("d", "d" * 1000)
    assert [k for k in "abcd" if await cache.exists(k)] == ["a", "c", "d"]


async def test_memory_limit_holds_and_accounting_returns_to_zero():
    cache = MemoryCache(max_bytes=20_000)
    for i in range(500):
        await cache.set(f"k{i % 70}", "x" * (i * 7 % 900), ttl_seconds=60)
        assert cache._bytes <= 20_000
    assert cache._bytes == sum(cache._size(k, v[0]) for k, v in cache._store.items())
    await cache.delete_pattern("k*")
    assert cache._bytes == 0 and not cache._store


async def test_value_larger_than_the_limit_is_skipped_without_evicting_others():
    cache = MemoryCache(max_bytes=2000)
    await cache.set("small", "s")
    await cache.set("huge", "h" * 5000)
    assert await cache.get("small") == "s" and await cache.get("huge") is None


async def test_memory_cache_hands_out_copies():
    cache = MemoryCache()
    await cache.set("k", {"n": 1})
    (await cache.get("k"))["n"] = 99
    assert await cache.get("k") == {"n": 1}


def test_default_limit_comes_from_settings(monkeypatch):
    monkeypatch.setattr(settings, "CACHE_MEMORY_MAX_MB", 3)
    assert MemoryCache().max_bytes == 3 * 1024 * 1024


# --------------------------------------------------------------------------- #
# Hotel API: cached and uncached responses (real MySQL data)
# --------------------------------------------------------------------------- #
HOTEL_PATHS = [
    "/api/v1/hotels/states",
    "/api/v1/hotels/search/autocomplete?q=Goa",
    "/api/v1/hotels/kerala",
    "/api/v1/hotels/rajasthan/jaipur",
]


@pytest.mark.parametrize("path", HOTEL_PATHS)
async def test_hotel_responses_identical_cached_and_uncached(client, backend, queries, path):
    fresh = await client.get(path)
    assert fresh.status_code == 200 and queries
    queries.clear()
    cached = await client.get(path)
    assert not queries, "second request still queried MySQL"
    assert cached.content == fresh.content
    assert cached.headers["content-type"] == fresh.headers["content-type"]


async def test_hotel_response_matches_unwrapped_query_output(client, backend):
    """The format is what FastAPI produced straight from the database rows, before any cache."""
    from flight_aggregator.api.routers import hotels

    raw = hotels._query_city_hotels_detail_sync("rajasthan", "jaipur", None)
    assert any(isinstance(h["rating"], Decimal) for h in raw["hotels"])
    assert (await client.get("/api/v1/hotels/rajasthan/jaipur")).content == _render(raw)
    raw = hotels._query_state_hotels_hub_sync("kerala", "kerala")
    assert (await client.get("/api/v1/hotels/kerala")).content == _render(raw)


async def test_shared_entries_echo_each_requests_own_input(client, backend, monkeypatch):
    from flight_aggregator.api.routers import hotels

    monkeypatch.setattr(
        hotels, "_query_city_hotels_detail_sync", lambda state, city, category: {"category_filter": category or "all"}
    )
    for q in ("goa", "GOA"):
        assert (await client.get(f"/api/v1/hotels/search/autocomplete?q={q}")).json()["query"] == q
    for cat in ("hotel", "Hotel"):
        res = await client.get(f"/api/v1/hotels/rajasthan/jaipur?category={cat}")
        assert res.json()["category_filter"] == cat


async def test_twenty_simultaneous_requests_query_once(client, backend, queries):
    responses = await asyncio.gather(*[client.get("/api/v1/hotels/states") for _ in range(20)])
    assert len({r.content for r in responses}) == 1 and responses[0].status_code == 200
    assert len(queries) == 1


async def test_flight_schedule_with_datetimes_survives_the_cache(backend):
    from flight_aggregator.services.flight_schedule_service import FlightScheduleService

    raw = FlightScheduleService.get_route_schedule("delhi", "mumbai")
    assert isinstance(raw["origin_airport"]["created_at"], datetime)
    await backend.set("hotels:flight-sample", raw, ttl_seconds=60)
    assert _render(await backend.get("hotels:flight-sample")) == _render(raw)


# --------------------------------------------------------------------------- #
# clear_cache.py
# --------------------------------------------------------------------------- #
def _clear_command():
    spec = importlib.util.spec_from_file_location("clear_cache", ROOT / "backend" / "scripts" / "clear_cache.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("backend", ["redis"], indirect=True)
async def test_clear_command_removes_only_the_chosen_sections(backend, monkeypatch, capsys):
    monkeypatch.setattr(settings, "CACHE_BACKEND", "redis")
    command = _clear_command()
    keys = ["hotels:states", "flight_search:x", "train_search:x", "bus_search:x", "rl:1.2.3.4"]
    for key in keys:
        await backend.set(key, 1, ttl_seconds=60)
    before = await backend.generation()

    assert await asyncio.to_thread(command.main, ["hotels"]) == 0
    assert [k for k in keys if await backend.exists(k)] == keys[1:]
    assert await backend.generation() != before  # loads already running will not be stored

    assert await asyncio.to_thread(command.main, ["--all"]) == 0
    assert [k for k in keys if await backend.exists(k)] == ["rl:1.2.3.4"]
    assert await backend.exists(GENERATION_KEY)
    assert "hotels: 1 cached entries removed" in capsys.readouterr().out


def test_clear_command_reports_failure_when_redis_is_down(monkeypatch, capsys):
    monkeypatch.setattr(settings, "CACHE_BACKEND", "redis")
    monkeypatch.setattr(settings, "REDIS_URL", "redis://127.0.0.1:1/15")
    assert _clear_command().main(["--all"]) == 1
    assert "Nothing cleared" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [[], ["nonsense"], ["--all", "hotels"]])
def test_clear_command_rejects_unclear_requests(argv):
    with pytest.raises(SystemExit) as exc:
        _clear_command().main(argv)
    assert exc.value.code == 2


# --------------------------------------------------------------------------- #
# Flight pages must not create routes; the admin panel must
# --------------------------------------------------------------------------- #
def _route_count() -> int:
    with get_db_connection() as conn:
        return conn.execute("SELECT COUNT(*) FROM routes").fetchone()[0]


def _pair_without_route():
    with get_db_connection() as conn:
        row = conn.execute("""
            SELECT a.id AS a_id, b.id AS b_id, a.iata_code AS a_code, b.iata_code AS b_code, a.city AS a_city, b.city AS b_city
            FROM airports a JOIN airports b ON a.id <> b.id AND a.city <> b.city
            LEFT JOIN routes r ON r.origin_airport_id = a.id AND r.destination_airport_id = b.id
            WHERE r.id IS NULL AND a.latitude IS NOT NULL AND b.latitude IS NOT NULL
            ORDER BY a.id, b.id LIMIT 1
        """).fetchone()
    assert row, "test data has a route for every airport pair"
    return row


async def test_unknown_pair_page_works_without_creating_a_route(client, queries):
    from flight_aggregator.services.flight_schedule_service import FlightScheduleService as F

    pair = _pair_without_route()
    before = _route_count()
    data = F.get_route_schedule(pair["a_code"], pair["b_code"])
    assert data["flights"] == [] and data["total_flights"] == 0 and data["distance_km"] > 0

    page = await client.get(f"/flight-schedule/{data['source_slug']}-{data['destination_slug']}.html")
    assert page.status_code == 200 and data["origin_airport"]["city"] in page.text
    api = await client.get(f"/api/flight-schedule/schedule?source={pair['a_code']}&destination={pair['b_code']}")
    assert api.status_code == 200 and api.json()["total_flights"] == 0
    assert _route_count() == before
    assert not [q for q in queries if q.upper().startswith(("INSERT", "UPDATE", "DELETE"))]


def test_admin_can_still_create_a_route_and_the_page_uses_it():
    from flight_aggregator.services.admin_service import AdminService
    from flight_aggregator.services.flight_schedule_service import FlightScheduleService as F

    pair = _pair_without_route()
    created = AdminService.create_record("routes", {
        "origin_airport_id": pair["a_id"], "destination_airport_id": pair["b_id"], "distance_km": 4321,
    })
    try:
        assert F.get_route_schedule(pair["a_code"], pair["b_code"])["distance_km"] == 4321
    finally:
        AdminService.delete_record("routes", created["id"])

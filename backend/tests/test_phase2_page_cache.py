"""
Caching of railway, flight schedule, city bus and sitemap pages.

Everything goes through the real app and real MySQL (test schema). The `backend` fixture runs each
test on MemoryCache and on real Redis (skipped without Redis unless REQUIRE_REDIS=1).
"""

import asyncio
import os
import socket
import time

import pytest
import pytest_asyncio

import flight_aggregator.cache as cache_mod
import flight_aggregator.cache.redis_cache as redis_mod
from flight_aggregator.cache import make_key
from flight_aggregator.cache.memory_cache import MemoryCache
from flight_aggregator.cache.redis_cache import RedisCache
from flight_aggregator.cache.sections import (
    CACHE_SECTIONS, TABLE_SECTIONS, TTL_AUTOCOMPLETE, TTL_SCHEDULES, TTL_SITEMAP,
)
from flight_aggregator.core.config import settings
from flight_aggregator.core.db_helper import MySQLCursorWrapper, get_db_connection
from flight_aggregator.services.admin_service import TABLE_DEFINITIONS

# path -> seconds its data may be cached
PAGES = {
    "/railway-timetable/": TTL_SCHEDULES,
    "/railway-timetable/trains-to-new-delhi.html": TTL_SCHEDULES,
    "/railway-timetable/trains-from-new-delhi-to-howrah-jn.html": TTL_SCHEDULES,
    "/railway-timetable/12951-not-the-slug.html": TTL_SCHEDULES,
    "/api/railway-timetable/stations?term=Del": TTL_AUTOCOMPLETE,
    "/api/railway-timetable/trains?term=129": TTL_AUTOCOMPLETE,
    "/api/railway-timetable/check?train=12951": TTL_SCHEDULES,
    "/api/railway-timetable/live-fares?origin=NDLS&destination=HWH&travel_date=2026-12-20": TTL_SCHEDULES,
    "/flight-schedule/": TTL_SCHEDULES,
    "/flight-schedule/delhi-mumbai.html": TTL_SCHEDULES,
    "/flight-schedule/delhi-mumbai.html?stops=nonstop": TTL_SCHEDULES,
    "/flight-schedule/delhi-flight-schedule.html": TTL_SCHEDULES,
    "/flight-schedule/flights-to-delhi.html": TTL_SCHEDULES,
    "/api/flight-schedule/schedule?source=delhi&destination=mumbai": TTL_SCHEDULES,
    "/api/flight-schedule/autocomplete/airports?q=Mum": TTL_AUTOCOMPLETE,
    "/dtc-bus-route/": TTL_SCHEDULES,
    "/bmtc-bus-route/": TTL_SCHEDULES,
    "/dtc-bus-route/bus-from-dhaula-kuan-to-kashmere-gate.html": TTL_SCHEDULES,
    "/api/dtc-bus/routes?limit=5": TTL_SCHEDULES,
    "/api/city-bus/autocomplete/stops?q=Kas&city=Delhi": TTL_AUTOCOMPLETE,
    "/api/city-bus/autocomplete/buses?q=10": TTL_AUTOCOMPLETE,
    "/flight-schedule/sitemap.xml": TTL_SITEMAP,
    "/railway-timetable/sitemap.xml": TTL_SITEMAP,
    "/hotels/sitemap.xml": TTL_SITEMAP,
    "/dtc-bus-route/sitemap.xml": TTL_SITEMAP,
}


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)


@pytest_asyncio.fixture(params=["memory", "redis"])
async def backend(request, monkeypatch):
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
    seen = []
    original = MySQLCursorWrapper.execute

    def _record(self, query, params=None):
        seen.append(" ".join(query.split()))
        return original(self, query, params)

    monkeypatch.setattr(MySQLCursorWrapper, "execute", _record)
    return seen


async def _ttls(cache) -> dict:
    if isinstance(cache, MemoryCache):
        return {k: v[1] - time.time() for k, v in cache._store.items()}
    client = await cache._get_client()
    return {k: await client.ttl(k) async for k in client.scan_iter() if k != redis_mod.GENERATION_KEY}


def _uncached(monkeypatch):
    """Make the routers call the query functions directly, as they did before caching."""
    from flight_aggregator.api.routers import dtc_bus, flight_schedule, railway_timetable, sitemaps
    from starlette.concurrency import run_in_threadpool

    async def direct(prefix, ttl, func, *args, **kwargs):
        return await run_in_threadpool(func, *args, **kwargs)

    for module in (dtc_bus, flight_schedule, railway_timetable, sitemaps):
        monkeypatch.setattr(module, "cached_query", direct)


# --------------------------------------------------------------------------- #
# Miss, hit, identical output, durations
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("path", PAGES)
async def test_miss_then_hit_identical_to_uncached(client, backend, queries, path):
    with pytest.MonkeyPatch.context() as mp:
        _uncached(mp)
        direct = await client.get(path)
    assert direct.status_code == 200 and queries, direct.status_code

    queries.clear()
    miss = await client.get(path)
    assert queries, "first request should have queried MySQL"
    queries.clear()
    hit = await client.get(path)
    assert not queries, f"second request still queried MySQL: {queries[:2]}"

    assert direct.content == miss.content == hit.content
    for header in ("content-type", "cache-control", "etag"):
        assert direct.headers.get(header) == miss.headers.get(header) == hit.headers.get(header)

    ttls = await _ttls(backend)
    assert ttls
    for key, left in ttls.items():
        assert PAGES[path] - 30 < left <= PAGES[path], (key, left)


async def test_agreed_durations():
    assert 600 <= TTL_SCHEDULES <= 1800 and 180 <= TTL_AUTOCOMPLETE <= 300 and 3600 <= TTL_SITEMAP <= 21600


@pytest.mark.parametrize("path,status", [
    ("/flight-schedule/nowhere-noplace.html", 404),
    ("/railway-timetable/no-such-train.html", 404),
    ("/dtc-bus-route/route-for-zzzzz.html", 404),
    ("/api/dtc-bus/routes/zzzzz", 404),
    ("/api/flight-schedule/schedule?source=zzz&destination=qqq", 404),
    ("/flight-schedule/bangalore-mumbai.html", 301),
    ("/railway-timetable/12951.html", 301),
])
async def test_errors_and_redirects_are_unchanged(client, backend, path, status):
    with pytest.MonkeyPatch.context() as mp:
        _uncached(mp)
        direct = await client.get(path)
    responses = [await client.get(path) for _ in range(2)]
    for r in responses:
        assert r.status_code == direct.status_code == status
        assert r.content == direct.content and r.headers.get("location") == direct.headers.get("location")


async def test_autocomplete_ignores_case_and_shares_one_entry(client, backend, queries):
    first = await client.get("/api/railway-timetable/stations?term=DEL")
    queries.clear()
    second = await client.get("/api/railway-timetable/stations?term=%20del")
    assert first.content == second.content and first.json() and not queries


def test_keys_keep_different_arguments_apart():
    calls = [("a:b", "c"), ("a", "b:c"), ("a", "b", "c"), ("a", None), ("a", "None"), ("a", ""), ("1",), (1,)]
    assert len({make_key("rail:x", *c) for c in calls}) == len(calls)
    assert make_key("p", city="Delhi", limit=5) == make_key("p", limit=5, city="Delhi")
    assert len(make_key("p", "x" * 5000)) < 100


# --------------------------------------------------------------------------- #
# Expiration and concurrency
# --------------------------------------------------------------------------- #
async def test_expired_data_is_loaded_again(client, backend, queries, monkeypatch):
    from flight_aggregator.api.routers import railway_timetable

    monkeypatch.setattr(railway_timetable, "TTL_AUTOCOMPLETE", 1)
    path = "/api/railway-timetable/stations?term=mumbai"
    first = await client.get(path)
    queries.clear()
    await client.get(path)
    assert not queries
    await asyncio.sleep(1.3)
    again = await client.get(path)
    assert queries and again.content == first.content


@pytest.mark.parametrize("path", [
    "/dtc-bus-route/bus-from-dhaula-kuan-to-kashmere-gate.html",
    "/flight-schedule/delhi-mumbai.html",
    "/railway-timetable/sitemap.xml",
])
async def test_simultaneous_requests_cost_the_queries_of_one(client, backend, queries, path):
    await client.get(path)
    single = len(queries)
    for patterns in CACHE_SECTIONS.values():
        for pattern in patterns:
            await backend.delete_pattern(pattern)
    queries.clear()
    responses = await asyncio.gather(*[client.get(path) for _ in range(15)])
    assert len({r.content for r in responses}) == 1 and responses[0].status_code == 200
    assert len(queries) == single


# --------------------------------------------------------------------------- #
# Invalidation after admin edits (through the admin API)
# --------------------------------------------------------------------------- #
def test_every_admin_table_has_a_cache_section():
    assert set(TABLE_SECTIONS) == set(TABLE_DEFINITIONS)
    assert set(TABLE_SECTIONS.values()) <= set(CACHE_SECTIONS)


@pytest_asyncio.fixture
async def admin(client):
    from flight_aggregator.api.app import app
    from flight_aggregator.api.dependencies import require_admin_user

    user = {"id": 1, "username": "pytest", "role": "superadmin", "is_admin": True}
    app.dependency_overrides[require_admin_user] = lambda: user
    yield client
    app.dependency_overrides.pop(require_admin_user, None)


def _scalar(sql, *params):
    with get_db_connection() as conn:
        return conn.execute(sql, params or None).fetchone()[0]


async def _ok(response):
    assert response.status_code == 200, response.text[:300]
    return response.json()


async def test_admin_create_update_delete_show_up_immediately(admin, backend):
    """Bus route: the public page follows each admin action without waiting for expiry."""
    page = "/api/city-bus/autocomplete/buses?q=pytest-9&city=Delhi"
    assert (await admin.get(page)).json() == []
    # bus_info.id has no auto-increment, so the panel needs an explicit id
    row = {"id": 99000001, "bus_no": "PYTEST-9", "origin_stationname": "Old Depot", "destination_stationname": "B", "slug": "pytest-9", "city": "Delhi"}
    created = (await _ok(await admin.post("/api/v1/admin/data/bus_info", json=row)))["data"]
    try:
        assert (await admin.get(page)).json()[0]["origin"] == "Old Depot"
        await _ok(await admin.put(f"/api/v1/admin/data/bus_info/{created['id']}", json={"origin_stationname": "New Depot"}))
        assert (await admin.get(page)).json()[0]["origin"] == "New Depot"
    finally:
        await _ok(await admin.delete(f"/api/v1/admin/data/bus_info/{created['id']}"))
    assert (await admin.get(page)).json() == []


@pytest.mark.parametrize("table,column,path", [
    ("rail_stations", "stationname", "/api/railway-timetable/stations?term=NDLS"),
    ("rail_time", "trainname", "/api/railway-timetable/trains?term=12951"),
    ("airports", "name", "/api/flight-schedule/autocomplete/airports?q=del"),
    ("hotels", "name", "/api/v1/hotels/rajasthan/jaipur"),
])
async def test_admin_update_refreshes_each_section(admin, backend, table, column, path):
    where = {
        "rail_stations": "stationcode = 'NDLS'", "rail_time": "trainno = '12951'", "airports": "iata_code = 'DEL'",
        "hotels": "stateslug = 'rajasthan' AND cityslug = 'jaipur' AND is_active = 1 ORDER BY id LIMIT 1",
    }[table]
    pk = TABLE_DEFINITIONS[table]["primary_key"]
    record_id, old = _scalar(f"SELECT {pk} FROM {table} WHERE {where}"), _scalar(f"SELECT {column} FROM {table} WHERE {where}")
    url = f"/api/v1/admin/data/{table}/{record_id}"
    before = await admin.get(path)
    assert "PYTEST NAME" not in before.text
    try:
        await _ok(await admin.put(url, json={column: "PYTEST NAME"}))
        assert "PYTEST NAME" in (await admin.get(path)).text
    finally:
        await _ok(await admin.put(url, json={column: old}))
    after = await admin.get(path)
    assert "PYTEST NAME" not in after.text


async def test_bulk_delete_and_import_also_clear(admin, backend):
    page = "/api/city-bus/autocomplete/buses?q=pytest-imp&city=Delhi"
    assert (await admin.get(page)).json() == []
    csv = b"id,bus_no,origin_stationname,destination_stationname,slug,city\n99000002,PYTEST-IMP,A,B,pytest-imp,Delhi\n"

    async def upload(mode):
        return await _ok(await admin.post(
            "/api/v1/admin/upload/bus_info", data={"mode": mode}, files={"file": ("r.csv", csv, "text/csv")}
        ))

    await upload("append")
    ids = [_scalar("SELECT id FROM bus_info WHERE bus_no = ?", "PYTEST-IMP")]
    assert len((await admin.get(page)).json()) == 1
    await _ok(await admin.post("/api/v1/admin/data/bus_info/bulk-delete", json={"ids": ids}))
    assert (await admin.get(page)).json() == []


async def test_an_edit_clears_only_its_own_section(admin, backend, queries):
    for path in ("/api/railway-timetable/trains?term=129", "/api/city-bus/autocomplete/buses?q=10"):
        await admin.get(path)
    from flight_aggregator.api.routers.admin_manager import _invalidate_table_caches

    await _invalidate_table_caches("bus_info")
    queries.clear()
    await admin.get("/api/railway-timetable/trains?term=129")
    assert not queries
    await admin.get("/api/city-bus/autocomplete/buses?q=10")
    assert queries


# --------------------------------------------------------------------------- #
# Direct SQL import + clear command
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("backend", ["redis"], indirect=True)
async def test_direct_sql_change_appears_after_the_clear_command(client, backend, monkeypatch):
    from flight_aggregator.cache.clear import clear_sections

    monkeypatch.setattr(settings, "CACHE_BACKEND", "redis")
    path = "/api/railway-timetable/trains?term=12951"
    old = (await client.get(path)).json()[0]["trainname"]

    def rename(name):
        with get_db_connection() as conn:
            conn.execute("UPDATE rail_time SET trainname = ? WHERE trainno = '12951'", (name,))

    try:
        rename("DIRECT SQL NAME")
        assert (await client.get(path)).json()[0]["trainname"] == old  # still cached
        assert await asyncio.to_thread(clear_sections, ["trains"]) == 0
        assert (await client.get(path)).json()[0]["trainname"] == "DIRECT SQL NAME"
    finally:
        rename(old)


# --------------------------------------------------------------------------- #
# Redis failures
# --------------------------------------------------------------------------- #
@pytest_asyncio.fixture
async def use_redis_url(monkeypatch):
    """Point the app at another (broken) Redis and close the connection afterwards."""
    caches = []

    def _use(url):
        caches.append(RedisCache(url))
        monkeypatch.setattr(cache_mod, "_cache_instance", caches[-1])

    yield _use
    for cache in caches:
        await (await cache._get_client(even_if_paused=True)).aclose()


@pytest.mark.parametrize("path", [
    "/railway-timetable/", "/flight-schedule/delhi-mumbai.html", "/dtc-bus-route/", "/dtc-bus-route/sitemap.xml",
])
async def test_pages_work_without_redis_and_wait_only_once(client, queries, use_redis_url, path):
    with pytest.MonkeyPatch.context() as mp:
        _uncached(mp)
        expected = await client.get(path)
    use_redis_url("redis://127.0.0.1:1/15")
    assert (await client.get(path)).content == expected.content  # pays the connection timeout

    queries.clear()
    started = time.perf_counter()
    response = await client.get(path)
    assert response.status_code == 200 and response.content == expected.content and queries
    assert time.perf_counter() - started < 1.5


async def test_hung_redis_does_not_hang_pages(client, use_redis_url):
    server = socket.socket()  # accepts connections but never answers
    server.bind(("127.0.0.1", 0))
    server.listen(5)
    try:
        use_redis_url(f"redis://127.0.0.1:{server.getsockname()[1]}/15")
        response = await asyncio.wait_for(client.get("/api/railway-timetable/stations?term=del"), 15)
        assert response.status_code == 200 and response.json()
    finally:
        server.close()


@pytest.mark.parametrize("backend", ["redis"], indirect=True)
async def test_caching_resumes_after_redis_comes_back(client, backend, queries, monkeypatch):
    monkeypatch.setattr(redis_mod, "RETRY_AFTER_SECONDS", 0.2)
    path = "/api/railway-timetable/stations?term=del"
    backend.note_failure(ConnectionError("connection lost"), "test")
    await client.get(path)
    assert await _keys_while_paused(backend) == []
    await asyncio.sleep(0.3)
    await client.get(path)
    queries.clear()
    await client.get(path)
    assert not queries


async def _keys_while_paused(cache):
    client = await cache._get_client(even_if_paused=True)
    return [k async for k in client.scan_iter("rail:*")]


@pytest.mark.parametrize("backend", ["redis"], indirect=True)
async def test_invalidation_is_attempted_even_while_paused(backend):
    await backend.set("rail:x", 1, ttl_seconds=60)
    backend.note_failure(ConnectionError("blip"), "test")
    assert await backend.get("rail:x") is None  # skipped
    assert await backend.delete_pattern("rail:*") == 1


async def test_mysql_error_is_not_cached(client, backend, monkeypatch):
    from flight_aggregator.services.railway_timetable_service import RailwayTimetableService as R

    async def call():
        return await cache_mod.cached_query("rail:t", 60, R.search_stations, "del", limit=3)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(MySQLCursorWrapper, "execute", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db down")))
        with pytest.raises(RuntimeError):
            await call()
    assert len(await call()) == 3

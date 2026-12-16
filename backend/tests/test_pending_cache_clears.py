"""
Admin edits made while Redis is unreachable: the old page must not come back with Redis, also if the
application was restarted in between.

The real test Redis is reached through a small proxy that the tests cut and restore, so Redis keeps the
out-of-date entries during the "outage", as in production.
"""
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import pytest
import pytest_asyncio

import flight_aggregator.cache as cache_mod
import flight_aggregator.cache.pending as pending_mod
import flight_aggregator.cache.redis_cache as redis_mod
from flight_aggregator.cache.memory_cache import MemoryCache
from flight_aggregator.cache.pending import PendingClears, everything, pending_clears
from flight_aggregator.cache.redis_cache import RedisCache
from flight_aggregator.core.config import settings
from flight_aggregator.core.db_helper import get_db_connection

SRC = Path(__file__).resolve().parents[1] / "src"


class Proxy:
    """Forwards to the test Redis until cut() is called."""

    def __init__(self):
        self.target = urlsplit(settings.REDIS_URL)
        self.server, self.port, self.links = None, None, set()

    async def _link(self, reader, writer):
        out_reader, out_writer = await asyncio.open_connection(self.target.hostname, self.target.port or 6379)
        self.links |= {writer, out_writer}

        async def copy(source, sink):
            try:
                while data := await source.read(65536):
                    sink.write(data)
                    await sink.drain()
            except (ConnectionError, OSError):
                pass
            finally:
                sink.close()

        await asyncio.gather(copy(reader, out_writer), copy(out_reader, writer))

    async def restore(self):
        self.server = await asyncio.start_server(self._link, "127.0.0.1", self.port or 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def cut(self):
        self.server.close()
        for writer in self.links:
            writer.close()
        self.links.clear()
        await asyncio.sleep(0.05)

    @property
    def url(self):
        return urlunsplit(self.target._replace(netloc=f"127.0.0.1:{self.port}"))


@pytest.fixture(autouse=True)
def _own_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "CACHE_PENDING_DIR", str(tmp_path / "pending"))
    monkeypatch.setattr(settings, "CACHE_BACKEND", "redis")
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)
    monkeypatch.setattr(redis_mod, "RETRY_AFTER_SECONDS", 0.2)
    monkeypatch.setattr(cache_mod, "RETRY_AFTER_SECONDS", 0.1)


@pytest_asyncio.fixture
async def direct():
    """The test Redis itself, not through the proxy."""
    cache = RedisCache(settings.REDIS_URL)
    if not await cache.health_check():
        if os.getenv("REQUIRE_REDIS"):
            pytest.fail("Redis required but not reachable for tests")
        pytest.skip("Redis not reachable")
    client = await cache._get_client()
    await client.flushdb()
    yield client
    await client.aclose()


@pytest_asyncio.fixture
async def proxy(direct):
    p = Proxy()
    await p.restore()
    yield p
    await p.cut()


@pytest_asyncio.fixture
async def app_cache(proxy, monkeypatch):
    """Use start() like an application start: a new cache object, nothing remembered in memory."""
    started = []

    def start():
        cache = RedisCache(proxy.url)
        started.append(cache)
        monkeypatch.setattr(cache_mod, "_cache_instance", cache)
        return cache

    yield start
    for cache in started:
        await (await cache._get_client(even_if_paused=True)).aclose()


@pytest_asyncio.fixture
async def admin(client):
    from flight_aggregator.api.app import app
    from flight_aggregator.api.dependencies import require_admin_user

    app.dependency_overrides[require_admin_user] = lambda: {"id": 1, "username": "pytest", "role": "superadmin", "is_admin": True}
    yield client
    app.dependency_overrides.pop(require_admin_user, None)


PAGE = "/api/railway-timetable/stations?term=NDLS"


@pytest.fixture
def station():
    with get_db_connection() as conn:
        old = conn.execute("SELECT stationname FROM rail_stations WHERE stationcode = 'NDLS'").fetchone()[0]
    yield old
    with get_db_connection() as conn:
        conn.execute("UPDATE rail_stations SET stationname = ? WHERE stationcode = 'NDLS'", (old,))


async def _rename(admin, name):
    res = await admin.put("/api/v1/admin/data/rail_stations/NDLS", json={"stationname": name})
    assert res.status_code == 200, res.text


async def _name(admin):
    res = await admin.get(PAGE)
    assert res.status_code == 200
    return res.json()[0]["name"]


# --------------------------------------------------------------------------- #
# The reported problem
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("restart", [False, True], ids=["same process", "restarted"])
async def test_edit_during_an_outage_is_visible_when_redis_returns(admin, proxy, app_cache, direct, station, restart):
    app_cache()
    assert await _name(admin) == station  # cached
    await proxy.cut()

    await _rename(admin, "NEW NAME")  # the edit itself still succeeds
    assert await _name(admin) == "NEW NAME"  # served from MySQL meanwhile
    assert pending_clears.any()
    assert [k async for k in direct.scan_iter("rail:*")]  # Redis still holds the old page

    if restart:
        app_cache()
    await proxy.restore()
    await asyncio.sleep(0.3)
    assert await _name(admin) == "NEW NAME"  # was the old name for up to 30 minutes
    assert not pending_clears.any()
    assert await _name(admin) == "NEW NAME"


async def test_background_task_clears_without_any_visitor(admin, proxy, app_cache, direct, station):
    app_cache()
    await _name(admin)
    await proxy.cut()
    await _rename(admin, "NEW NAME")
    task = asyncio.create_task(cache_mod.retry_pending_clears())
    try:
        await asyncio.sleep(0.5)
        assert pending_clears.any() and not task.done()  # keeps trying while Redis is away
        await proxy.restore()
        for _ in range(60):
            if not pending_clears.any():
                break
            await asyncio.sleep(0.1)
        assert not pending_clears.any()
        assert not [k async for k in direct.scan_iter("rail:*")]
    finally:
        task.cancel()


async def test_edits_while_running_on_the_memory_cache_reach_redis_later(admin, proxy, app_cache, direct, station, monkeypatch):
    """Redis was down when the application started, so it uses its own memory until the next restart."""
    app_cache()
    assert await _name(admin) == station
    monkeypatch.setattr(cache_mod, "_cache_instance", MemoryCache())
    await _rename(admin, "NEW NAME")
    assert await _name(admin) == "NEW NAME" and pending_clears.any()
    app_cache()  # restarted, Redis available again
    assert await _name(admin) == "NEW NAME"


def test_a_killed_process_does_not_lose_the_clear(direct):
    """Two real processes: the first is killed during the outage, the second is a fresh start."""
    import redis

    sync = redis.Redis.from_url(settings.REDIS_URL)
    sync.set("rail:old-page", json.dumps("old"))
    sync.set("hotels:other", json.dumps("keep"))

    def run(redis_url, code):
        env = dict(os.environ, REDIS_URL=redis_url, CACHE_BACKEND="redis", CACHE_PENDING_DIR=settings.CACHE_PENDING_DIR, PYTHONPATH=str(SRC))
        return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=90)

    run("redis://127.0.0.1:1/15", "import asyncio, os\nfrom flight_aggregator.cache import changing\n"
        "async def main():\n    async with changing(['rail:*']):\n        pass\n    os._exit(1)\nasyncio.run(main())")
    assert pending_clears.any() and sync.get("rail:old-page")

    second = run(settings.REDIS_URL, "import asyncio\nfrom flight_aggregator.cache import get_cache\n"
                 "async def main():\n    c = await get_cache()\n    print('READ', await c.get('rail:old-page'), await c.get('hotels:other'))\nasyncio.run(main())")
    assert "READ None keep" in second.stdout, second.stdout + second.stderr
    assert not pending_clears.any() and sync.get("rail:old-page") is None
    sync.close()


# --------------------------------------------------------------------------- #
# Details
# --------------------------------------------------------------------------- #
async def test_nothing_is_left_behind_when_redis_works(app_cache, direct):
    cache = app_cache()
    await cache.set("rail:x", 1, ttl_seconds=60)
    async with cache_mod.changing(["rail:*"]):
        pass
    assert not await direct.exists("rail:x") and not pending_clears.any()


async def test_old_data_is_never_served_if_the_clear_still_fails(proxy, app_cache, direct, monkeypatch):
    cache = app_cache()
    await cache.set("rail:x", "old", ttl_seconds=60)
    pending_clears.add(["rail:*"])

    async def fails(pattern):
        raise ConnectionError("lost again")

    monkeypatch.setattr(cache, "delete_pattern_or_raise", fails)
    assert await cache.get("rail:x") is None and pending_clears.any()


async def test_a_clear_recorded_during_the_retry_is_kept(app_cache, monkeypatch):
    cache = app_cache()
    pending_clears.add(["rail:*"])
    original = cache.delete_pattern_or_raise

    async def and_another_edit(pattern):
        pending_clears.add(["rail:*"])
        return await original(pattern)

    monkeypatch.setattr(cache, "delete_pattern_or_raise", and_another_edit)
    await cache.clear_pending()
    assert len(pending_clears.read()) == 1


async def test_deleting_one_key_is_literal_and_also_retried(proxy, app_cache, direct):
    cache = app_cache()
    for key in ('rail:ac:[["a*"],{}]', 'rail:ac:[["ab"],{}]'):
        await cache.set(key, 1, ttl_seconds=60)
    await cache.delete('rail:ac:[["a*"],{}]')
    assert await direct.keys("rail:ac*") == ['rail:ac:[["ab"],{}]']


def test_damaged_file_clears_everything_and_unfinished_files_are_ignored():
    folder = Path(settings.CACHE_PENDING_DIR)
    folder.mkdir(parents=True)
    (folder / "half-written.json.tmp").write_text('["rai')
    assert not pending_clears.any()
    (folder / "damaged.json").write_text('["rai')
    assert pending_clears.read() == {"damaged.json": everything()}
    pending_clears.done(["damaged.json"])
    assert not pending_clears.any()


def test_long_outage_does_not_pile_up_files(monkeypatch):
    monkeypatch.setattr(pending_mod, "MAX_FILES", 5)
    for i in range(23):
        pending_clears.add([f"flight_search:{i}:*"])
        assert len(pending_clears.read()) <= 6
    assert set(everything()) <= {p for patterns in pending_clears.read().values() for p in patterns}


def test_unwritable_folder_falls_back_to_memory(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("")
    monkeypatch.setattr(settings, "CACHE_PENDING_DIR", str(blocker / "sub"))
    clears = PendingClears()
    token = clears.add(["rail:*"])
    assert clears.any() and clears.read() == {token: ["rail:*"]}
    clears.done([token])
    assert not clears.any()


def test_clear_command_is_saved_when_redis_is_down(monkeypatch, capsys):
    from flight_aggregator.cache.clear import clear_sections

    monkeypatch.setattr(settings, "REDIS_URL", "redis://127.0.0.1:1/15")
    assert clear_sections(["trains"]) == 1
    assert "The request is saved" in capsys.readouterr().err
    assert "rail:*" in next(iter(pending_clears.read().values()))


async def test_memory_only_setup_records_nothing(monkeypatch):
    monkeypatch.setattr(settings, "CACHE_BACKEND", "memory")
    monkeypatch.setattr(cache_mod, "_cache_instance", MemoryCache())
    async with cache_mod.changing(["rail:*"]):
        pass
    assert not pending_clears.any()


def test_checking_for_pending_clears_is_cheap():
    started = time.perf_counter()
    for _ in range(200):
        pending_clears.any()
    assert (time.perf_counter() - started) / 200 < 0.002

"""
Crash the writing process at every step between a database edit and its cache clear.

Each case uses real processes, MySQL (test schema) and Redis (test index): a child process edits a train
name through the admin write path and is killed at one step. Afterwards the page must show what MySQL
holds, never the old cached name.
"""
import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
import pytest_asyncio

import flight_aggregator.cache as cache_mod
import flight_aggregator.cache.pending as pending_mod
from flight_aggregator.cache.pending import PendingClears, pending_clears
from flight_aggregator.cache.redis_cache import RedisCache
from flight_aggregator.core.config import settings
from flight_aggregator.core.db_helper import get_db_connection

SRC = Path(__file__).resolve().parents[1] / "src"
PAGE = "/api/railway-timetable/trains?term=12951"

CHILD = """
import asyncio, os, sys, logging
logging.disable(50)
import flight_aggregator.cache as cache
from flight_aggregator.cache.pending import PendingClears
from flight_aggregator.cache.redis_cache import RedisCache
from flight_aggregator.api.routers.admin_manager import _changing_table
from flight_aggregator.core.db_helper import get_db_connection, MySQLConnectionWrapper

stage = sys.argv[1]
def die(*a, **k): os._exit(9)

if stage == "before the intent": PendingClears.begin = die
if stage == "before the commit": MySQLConnectionWrapper.commit = die
if stage == "before finish": PendingClears.finish = die
if stage == "before Redis": RedisCache.carry_out = die
if stage == "during Redis":
    original = RedisCache.delete_pattern_or_raise
    async def one_then_die(self, pattern):
        if pattern.startswith("rail"): die()
        return await original(self, pattern)
    RedisCache.delete_pattern_or_raise = one_then_die
if stage == "after Redis": PendingClears.done = die

def edit():
    conn = get_db_connection()
    conn.execute("UPDATE rail_time SET trainname = 'NEW NAME' WHERE trainno = '12951'")
    conn.commit()
    conn.close()
    if stage == "after the commit": die()

async def main():
    async with _changing_table("rail_time"):
        await asyncio.to_thread(edit)
asyncio.run(main())
print("COMPLETED")
"""

STAGES = {  # step -> is the edit in MySQL?
    "before the intent": False, "before the commit": False, "after the commit": True, "before finish": True,
    "before Redis": True, "during Redis": True, "after Redis": True, "none": True,
}


@pytest.fixture(autouse=True)
def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "CACHE_PENDING_DIR", str(tmp_path / "pending"))
    monkeypatch.setattr(settings, "CACHE_BACKEND", "redis")
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)


@pytest.fixture
def train_name():
    def stored():
        with get_db_connection() as conn:
            return conn.execute("SELECT trainname FROM rail_time WHERE trainno = '12951'").fetchone()[0]

    old = stored()
    assert old != "NEW NAME"
    yield stored
    with get_db_connection() as conn:
        conn.execute("UPDATE rail_time SET trainname = ? WHERE trainno = '12951'", (old,))


@pytest_asyncio.fixture
async def start_app(monkeypatch):
    """start_app() = a fresh application process' cache object."""
    started = []

    async def start():
        cache = RedisCache(settings.REDIS_URL)
        if not await cache.health_check():
            if os.getenv("REQUIRE_REDIS"):
                pytest.fail("Redis required but not reachable for tests")
            pytest.skip("Redis not reachable")
        started.append(cache)
        monkeypatch.setattr(cache_mod, "_cache_instance", cache)
        return cache

    await (await (await start())._get_client()).flushdb()
    yield start
    for cache in started:
        await (await cache._get_client(even_if_paused=True)).aclose()


async def _edit_in_a_process(stage):
    env = dict(os.environ, CACHE_BACKEND="redis", REDIS_URL=settings.REDIS_URL, CACHE_PENDING_DIR=settings.CACHE_PENDING_DIR,
               MYSQL_DATABASE=settings.MYSQL_DATABASE, DATABASE_URL=settings.DATABASE_URL, PYTHONPATH=str(SRC))
    assert settings.MYSQL_DATABASE.endswith("_test")
    p = await asyncio.to_thread(subprocess.run, [sys.executable, "-c", CHILD, stage], env=env, capture_output=True, text=True, timeout=90)
    assert p.returncode == (0 if stage == "none" else 9), p.stdout + p.stderr


async def _shown(client):
    res = await client.get(PAGE)
    assert res.status_code == 200
    return res.json()[0]["trainname"]


@pytest.mark.parametrize("restart", [False, True], ids=["server kept running", "server restarted"])
@pytest.mark.parametrize("stage", STAGES)
async def test_crash_at_every_step(client, start_app, train_name, monkeypatch, stage, restart):
    old = train_name()
    assert await _shown(client) == old and await _shown(client) == old  # cached

    await _edit_in_a_process(stage)
    assert train_name() == ("NEW NAME" if STAGES[stage] else old)
    if restart:
        await start_app()

    # immediately: the page agrees with MySQL at every step
    assert await _shown(client) == train_name()

    # and still does once the dead process' intent has run out and caching has resumed
    monkeypatch.setattr(pending_mod, "LEASE_SECONDS", 0.0)
    await asyncio.sleep(0.05)
    assert await _shown(client) == train_name()
    assert not pending_clears.any() and not list(Path(settings.CACHE_PENDING_DIR).glob("*.open"))
    monkeypatch.setattr(pending_mod, "LEASE_SECONDS", 30.0)
    assert await _shown(client) == train_name() == await _shown(client)


async def test_page_is_right_during_a_long_edit_and_others_stay_cached(client, start_app, train_name):
    cache = await start_app()
    await cache.set("hotels:other", "kept", ttl_seconds=60)
    await _shown(client)
    async with cache_mod.changing(["rail:*"]):
        with get_db_connection() as conn:
            conn.execute("UPDATE rail_time SET trainname = 'NEW NAME' WHERE trainno = '12951'")
        assert await _shown(client) == "NEW NAME"  # committed, not yet cleared
        assert await cache.get("hotels:other") == "kept"
    assert await _shown(client) == "NEW NAME" and not pending_clears.any()


async def test_value_loaded_before_the_commit_does_not_survive(client, start_app, train_name):
    """Another visitor loads and caches the old name while the edit is still uncommitted."""
    old = train_name()
    async with cache_mod.changing(["rail:*"]):
        assert await _shown(client) == old
        with get_db_connection() as conn:
            conn.execute("UPDATE rail_time SET trainname = 'NEW NAME' WHERE trainno = '12951'")
    assert await _shown(client) == "NEW NAME"


async def test_failed_edit_still_clears_and_leaves_nothing(start_app):
    cache = await start_app()
    await cache.set("rail:x", 1, ttl_seconds=60)
    with pytest.raises(ValueError):
        async with cache_mod.changing(["rail:*"]):
            raise ValueError("duplicate")
    assert await cache.get("rail:x") is None
    assert not list(Path(settings.CACHE_PENDING_DIR).iterdir())


def test_running_edit_is_kept_alive_and_a_dead_one_expires(monkeypatch):
    monkeypatch.setattr(pending_mod, "LEASE_SECONDS", 0.6)
    monkeypatch.setattr(pending_mod, "REFRESH_SECONDS", 0.1)
    clears = PendingClears()
    token = clears.begin(["rail:*"])
    time.sleep(1.2)  # twice the lease: still refreshed
    assert clears.being_changed("rail:a") and not clears.being_changed("hotels:a") and not clears.any()
    clears._refreshers.pop(token).set()  # the process dies
    time.sleep(1.0)
    assert clears.any() and not clears.being_changed("rail:a")
    assert clears.read() == {f"{token}.json": ["rail:*"]}


def test_finishing_after_being_taken_for_dead_still_records_a_clear():
    """E.g. the computer slept during an import: others have already cleared, more was committed since."""
    clears = PendingClears()
    token = clears.begin(["rail:*"])
    clears._promote(f"{token}.open")
    clears.done([f"{token}.json"])
    due = clears.finish(token, ["rail:*"])
    assert clears.read() == {due: ["rail:*"]}


def test_every_admin_write_records_its_intent_first():
    source = (SRC / "flight_aggregator" / "api" / "routers" / "admin_manager.py").read_text(encoding="utf-8")
    lines = source.splitlines()
    for call in ("AdminService.create_record", "AdminService.update_record", "AdminService.delete_record", "AdminService.bulk_delete_records", "AdminService.import_records"):
        at = [i for i, line in enumerate(lines) if call in line]
        assert len(at) == 1 and any("async with" in line and "_changing_table" in line for line in lines[at[0] - 2: at[0]]), call


def test_scripts_record_their_intent_too(start_app, monkeypatch):
    from flight_aggregator.cache.clear import section_changing

    with pytest.raises(RuntimeError):
        with section_changing("trains"):
            assert pending_clears.being_changed("rail:x")
            raise RuntimeError("import stopped half way")
    assert not pending_clears.any() and not list(Path(settings.CACHE_PENDING_DIR).iterdir())

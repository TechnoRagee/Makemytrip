"""
TST-01 regression guards: the test process must never reach production MySQL or Redis,
and loop-bound resources (Redis clients, job-queue workers) must not cross event loops.
"""

import asyncio
from pathlib import Path

import pymysql
import pytest
from sqlalchemy.engine import make_url

import conftest as harness
from flight_aggregator.core.config import settings


def test_settings_point_only_at_test_resources():
    harness.assert_test_isolation()
    assert settings.MYSQL_DATABASE == harness.TEST_DB_NAME
    assert make_url(settings.DATABASE_URL).database == harness.TEST_DB_NAME
    assert settings.MYSQL_DATABASE not in harness.PROD_DB_NAMES
    assert harness._redis_db_index(settings.REDIS_URL) == harness.TEST_REDIS_DB != harness.PROD_REDIS_DB


def test_sync_db_helper_connects_to_test_schema():
    from flight_aggregator.core.db_helper import get_db_connection

    with get_db_connection("flight_aggregator") as conn:  # db_name argument is ignored by design
        cur = conn.cursor()
        cur.execute("SELECT DATABASE() AS db")
        row = cur.fetchone()
        db = row["db"] if isinstance(row, dict) else row[0]
    assert db == harness.TEST_DB_NAME


@pytest.mark.asyncio
async def test_async_engine_connects_to_test_schema():
    from sqlalchemy import text
    import flight_aggregator.core.database as core_db

    async with core_db.engine.connect() as conn:
        db = (await conn.execute(text("SELECT DATABASE()"))).scalar()
    assert db == harness.TEST_DB_NAME


@pytest.mark.parametrize("target", sorted(harness.PROD_DB_NAMES) + ["mysql", "information_schema"])
def test_tripwire_blocks_non_test_schema_connections(target):
    with pytest.raises(harness.ProductionAccessError):
        pymysql.connect(host=settings.MYSQL_HOST, port=int(settings.MYSQL_PORT), user=settings.MYSQL_USER,
                        password=settings.MYSQL_PASSWORD, database=target)


def test_tripwire_blocks_connections_without_schema():
    with pytest.raises(harness.ProductionAccessError):
        pymysql.connect(host=settings.MYSQL_HOST, port=int(settings.MYSQL_PORT), user=settings.MYSQL_USER,
                        password=settings.MYSQL_PASSWORD)


@pytest.mark.asyncio
async def test_tripwire_blocks_async_production_connection():
    import aiomysql

    with pytest.raises(harness.ProductionAccessError):
        await aiomysql.connect(host=settings.MYSQL_HOST, port=int(settings.MYSQL_PORT), user=settings.MYSQL_USER,
                               password=settings.MYSQL_PASSWORD, db=sorted(harness.PROD_DB_NAMES)[0])


@pytest.mark.parametrize("stmt", [
    # All are no-ops even if they were allowed (WHERE 1 = 0), so this test can never alter production.
    "UPDATE airlines SET name = name WHERE 1 = 0",
    "DELETE FROM airlines WHERE 1 = 0",
    "INSERT INTO airlines (iata_code, name) SELECT iata_code, name FROM airlines WHERE 1 = 0",
])
def test_production_mirror_session_refuses_writes(stmt):
    conn = harness._open_prod_readonly()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT @@session.transaction_read_only")
            assert cur.fetchone()[0] == 1
            with pytest.raises(pymysql.err.MySQLError) as exc:
                cur.execute(stmt)
            assert exc.value.args[0] == 1792  # ER_CANT_EXECUTE_IN_READ_ONLY_TRANSACTION
    finally:
        conn.close()


def test_test_admin_is_synthetic_and_not_superadmin():
    from flight_aggregator.core.db_helper import get_db_connection

    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT username, role FROM admin_users WHERE is_active = 1")
        rows = cur.fetchall()
    users = {
        (r["username"] if isinstance(r, dict) else r[0]): (r["role"] if isinstance(r, dict) else r[1]) for r in rows
    }
    assert users.get(harness.TEST_ADMIN_USERNAME) == harness.TEST_ADMIN_ROLE == "admin"


def test_redis_cache_uses_one_client_per_event_loop():
    from flight_aggregator.cache.redis_cache import RedisCache

    rc = RedisCache(settings.REDIS_URL)

    async def grab():
        a = await rc._get_client()
        b = await rc._get_client()
        assert a is b  # stable within a loop
        return a

    c1 = asyncio.run(grab())
    c2 = asyncio.run(grab())
    assert c1 is not c2  # a fresh loop never reuses another loop's client
    assert c1.connection_pool.connection_kwargs.get("db") == harness.TEST_REDIS_DB


def test_redis_round_trip_lands_in_test_db_only():
    import redis
    from flight_aggregator.cache.redis_cache import RedisCache

    rc = RedisCache(settings.REDIS_URL)

    async def roundtrip():
        if not await rc.health_check():
            pytest.skip("Redis not running")
        await rc.set("pytest:isolation:probe", {"ok": 1}, ttl_seconds=30)
        val = await rc.get("pytest:isolation:probe")
        await rc.delete("pytest:isolation:probe")
        return val

    assert asyncio.run(roundtrip()) == {"ok": 1}
    prod = redis.Redis.from_url(harness.PROD_REDIS_URL)
    try:
        assert not list(prod.scan_iter("pytest:*")), "test keys found in production Redis DB"
    finally:
        prod.close()


def test_job_queue_shutdown_from_foreign_loop_is_safe():
    from flight_aggregator.workers.async_queue import AsyncIOJobQueue

    q = AsyncIOJobQueue(concurrency=1)
    loop_a = asyncio.new_event_loop()
    try:
        loop_a.run_until_complete(q._ensure_workers())
        assert q._worker_tasks and q._loop is loop_a
        # Shutdown from another loop must not raise "attached to a different loop"
        asyncio.run(q.shutdown())
        assert q._worker_tasks, "foreign-loop shutdown must leave workers to their own loop"
        # Shutdown from the owning loop cleans up
        loop_a.run_until_complete(q.shutdown())
        assert not q._worker_tasks and q._loop is None
    finally:
        loop_a.close()


def test_audit_log_writes_to_temp_file_not_real_log():
    import json
    import logging
    from logging.handlers import RotatingFileHandler
    from flight_aggregator.services import audit_service

    audit_service._get_audit_file_logger().info(json.dumps({"probe": "pytest-isolation"}))
    # pytest adds its own capture handlers to the logger; only the app's own file handler matters
    handlers = logging.getLogger("flight_aggregator.audit_stream").handlers
    files = [Path(h.baseFilename) for h in handlers if isinstance(h, RotatingFileHandler)]
    assert files == [audit_service.AUDIT_LOG_FILE.resolve()]
    assert audit_service.AUDIT_LOG_FILE.resolve() != harness.PROD_AUDIT_LOG_FILE.resolve()
    assert "pytest-isolation" in audit_service.AUDIT_LOG_FILE.read_text(encoding="utf-8")

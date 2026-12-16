"""
Test harness with strict production isolation (TST-01).

Guarantees, enforced before ANY application module is imported:
  * MySQL: both the async engine (DATABASE_URL) and the sync db_helper (MYSQL_*)
    point at an isolated `*_test` schema. A connect-time tripwire raises if any
    code tries to open a MySQL connection to the production schema.
  * Redis: REDIS_URL points at a dedicated test DB index (default 15), which is
    flushed at session start. The production DB index is never written.
  * Production is only ever READ, through one MySQL session that is set to
    `TRANSACTION READ ONLY`, to mirror reference data into the test schema.

Test state is reset at session START (not end), so a killed run can never leave
the next run with a dirty schema.

Env knobs:
  TEST_MYSQL_DATABASE   test schema name (must end with `_test`), default flight_aggregator_test
  TEST_REDIS_DB         Redis DB index for tests, default 15
  TEST_MIRROR_REFRESH=1 force re-copy of large mirrored tables
  TEST_FLIGHT_DAYS      days of upcoming flights to mirror, default 7
"""

import atexit
import importlib.util
import logging
import os
import secrets
import shutil
import string
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

# --------------------------------------------------------------------------- #
# 1. Resolve production settings WITHOUT importing the application package.
#    (flight_aggregator.core.__init__ imports core.database, which creates the
#    async engine from settings at import time, so overrides must be env vars
#    set before the first app import.)
# --------------------------------------------------------------------------- #
ROOT_DIR = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT_DIR / "backend" / "src"
sys.path.insert(0, str(SRC_DIR))
sys.path.insert(0, str(ROOT_DIR / "backend"))

assert "flight_aggregator" not in sys.modules or "flight_aggregator.core" not in sys.modules, (
    "flight_aggregator.core was imported before conftest isolation ran"
)

_spec = importlib.util.spec_from_file_location(
    "_pytest_prod_config_probe", SRC_DIR / "flight_aggregator" / "core" / "config.py"
)
_probe_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_probe_mod)
_prod = _probe_mod.Settings()

from sqlalchemy.engine import make_url  # noqa: E402  (pure SQLAlchemy, no app import)

PROD_MYSQL_DB = _prod.MYSQL_DATABASE
PROD_ASYNC_DB = make_url(_prod.DATABASE_URL).database
PROD_REDIS_URL = _prod.REDIS_URL
PROD_DB_NAMES = {n for n in (PROD_MYSQL_DB, PROD_ASYNC_DB) if n}

TEST_DB_NAME = os.getenv("TEST_MYSQL_DATABASE", "flight_aggregator_test")
TEST_REDIS_DB = int(os.getenv("TEST_REDIS_DB", "15"))


def _redis_db_index(url: str) -> int:
    path = (urlsplit(url).path or "/0").strip("/")
    return int(path) if path.isdigit() else 0


PROD_REDIS_DB = _redis_db_index(PROD_REDIS_URL)

if not TEST_DB_NAME.lower().endswith("_test"):
    raise RuntimeError(f"Refusing to use non-isolated database '{TEST_DB_NAME}' for tests.")
if TEST_DB_NAME in PROD_DB_NAMES or any(n.lower().endswith("_test") for n in PROD_DB_NAMES):
    raise RuntimeError(f"Test schema '{TEST_DB_NAME}' collides with configured production schema {PROD_DB_NAMES}.")
if TEST_REDIS_DB == PROD_REDIS_DB:
    raise RuntimeError(f"TEST_REDIS_DB={TEST_REDIS_DB} equals the production Redis DB index.")

_split = urlsplit(PROD_REDIS_URL)
TEST_REDIS_URL = urlunsplit((_split.scheme, _split.netloc, f"/{TEST_REDIS_DB}", _split.query, _split.fragment))
TEST_DATABASE_URL = make_url(_prod.DATABASE_URL).set(database=TEST_DB_NAME).render_as_string(hide_password=False)

os.environ["MYSQL_DATABASE"] = TEST_DB_NAME
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["REDIS_URL"] = TEST_REDIS_URL
# Never let tests bootstrap admins from env into any DB
os.environ["ADMIN_INITIAL_USER"] = ""
os.environ["ADMIN_INITIAL_PASSWORD"] = ""
# The pipeline tests exercise the mock collection sources; they write only to the isolated
# *_test schema. Production keeps MOCK_DATA_ENABLED off (its default).
os.environ["MOCK_DATA_ENABLED"] = "true"
# Postponed cache clears of tests must not reach the real server
os.environ["CACHE_PENDING_DIR"] = tempfile.mkdtemp(prefix="flight_aggregator_test_clears_")

# --------------------------------------------------------------------------- #
# 2. Connect-time tripwire: no MySQL connection to a production schema, ever.
# --------------------------------------------------------------------------- #
import aiomysql  # noqa: E402
import pymysql  # noqa: E402

_REAL_PYMYSQL_CONNECT = pymysql.connect
_REAL_AIOMYSQL_CONNECT = aiomysql.connect


class ProductionAccessError(RuntimeError):
    pass


def _check_target(kwargs) -> None:
    target = kwargs.get("database") or kwargs.get("db")
    if isinstance(target, bytes):
        target = target.decode()
    if not target:
        raise ProductionAccessError("Tests may not open a MySQL connection without an explicit test schema.")
    if target in PROD_DB_NAMES or target != TEST_DB_NAME:
        raise ProductionAccessError(f"Blocked MySQL connection to schema '{target}' during tests (only '{TEST_DB_NAME}').")


def _guarded_pymysql_connect(*args, **kwargs):
    _check_target(kwargs)
    return _REAL_PYMYSQL_CONNECT(*args, **kwargs)


def _guarded_aiomysql_connect(*args, **kwargs):
    _check_target(kwargs)
    return _REAL_AIOMYSQL_CONNECT(*args, **kwargs)


pymysql.connect = _guarded_pymysql_connect
pymysql.Connect = _guarded_pymysql_connect
aiomysql.connect = _guarded_aiomysql_connect

# --------------------------------------------------------------------------- #
# 3. Now import the application (it sees only test settings).
# --------------------------------------------------------------------------- #
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from httpx import AsyncClient, ASGITransport  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from flight_aggregator.core.config import settings  # noqa: E402
import flight_aggregator.core.database as core_db  # noqa: E402

# Pool-less async engine for the whole process: pooled aiomysql connections are bound
# to the loop that opened them, and tests run several loops (pytest + TestClient).
core_db.engine = create_async_engine(settings.DATABASE_URL, echo=False, poolclass=NullPool)
core_db.AsyncSessionFactory = async_sessionmaker(
    bind=core_db.engine, class_=AsyncSession, expire_on_commit=False, autocommit=False, autoflush=False
)

from flight_aggregator.core.database import Base, get_db_session  # noqa: E402
import flight_aggregator.models  # noqa: E402,F401  (register all ORM tables)
from flight_aggregator.models.aviation import Airline, Airport  # noqa: E402
from flight_aggregator.models.bus import BusOperator  # noqa: E402
from flight_aggregator.models.railway import RailwayStation  # noqa: E402
import flight_aggregator.services.audit_service as audit_mod  # noqa: E402

# The audit file logger opens its file on first use: point it at a temp folder before the app
# is imported, so tests never write to the real logs/audit.log or logs/archive.
PROD_AUDIT_LOG_FILE = audit_mod.AUDIT_LOG_FILE
audit_mod.LOG_DIR = Path(tempfile.mkdtemp(prefix="flight_aggregator_test_logs_"))
audit_mod.AUDIT_LOG_FILE = audit_mod.LOG_DIR / "audit.log"


@atexit.register
def _remove_test_logs(folder=audit_mod.LOG_DIR) -> None:
    for handler in list(logging.getLogger("flight_aggregator.audit_stream").handlers):
        handler.close()  # Windows cannot delete a file that is still open
    shutil.rmtree(folder, ignore_errors=True)


from flight_aggregator.api.app import app  # noqa: E402
from flight_aggregator.workers import get_job_queue  # noqa: E402
import flight_aggregator.workers.async_queue as async_queue_mod  # noqa: E402
import flight_aggregator.services.refresher_service as refresher_mod  # noqa: E402
import flight_aggregator.services.train_service as train_svc_mod  # noqa: E402
import flight_aggregator.services.bus_service as bus_svc_mod  # noqa: E402
import flight_aggregator.services.multimodal_service as mm_svc_mod  # noqa: E402


def assert_test_isolation() -> None:
    """Hard checks that every data path resolves to test resources."""
    assert settings.MYSQL_DATABASE == TEST_DB_NAME, settings.MYSQL_DATABASE
    assert make_url(settings.DATABASE_URL).database == TEST_DB_NAME, "async DATABASE_URL not isolated"
    assert core_db.engine.url.database == TEST_DB_NAME, "async engine not isolated"
    assert _redis_db_index(settings.REDIS_URL) == TEST_REDIS_DB, settings.REDIS_URL
    assert _redis_db_index(settings.REDIS_URL) != PROD_REDIS_DB
    assert audit_mod.AUDIT_LOG_FILE != PROD_AUDIT_LOG_FILE, "audit log file not isolated"


assert_test_isolation()

TEST_ENGINE_URL = settings.DATABASE_URL
test_engine = create_async_engine(TEST_ENGINE_URL, echo=False, poolclass=NullPool)
TestSessionLocal = async_sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False)

# --------------------------------------------------------------------------- #
# 4. Session-start reset + read-only mirror of production reference data.
# --------------------------------------------------------------------------- #
# Large non-ORM tables used by sync (db_helper) pages/services: copied once, reused.
RAW_MIRROR_TABLES = ["hotels", "rail_route", "rail_time", "rail_stations", "bus_info", "bus_route_info"]
# ORM reference tables: re-copied every session after schema reset.
ORM_REFERENCE_TABLES = {
    "airlines", "airports", "aircraft", "routes", "data_sources", "fare_classes",
    "railway_stations", "trains", "train_schedules", "train_fares",
    "bus_operators", "bus_services", "bus_boarding_points", "bus_fares",
    "intracity_bus_routes", "intracity_city_summaries", "flight_schedules", "flight_status",
}
# Never copied (history, credentials, append-only logs): tests start them empty.
NEVER_COPIED = {"raw_data_archives", "search_results", "collection_runs", "audit_logs", "admin_users"}
FLIGHT_DAYS = int(os.getenv("TEST_FLIGHT_DAYS", "7"))
MIRROR_STATE_TABLE = "_pytest_mirror_state"

TEST_ADMIN_USERNAME = "pytest-admin"
# Same role as the production admin accounts the security suite was written against
# (it asserts that this account is NOT a superadmin).
TEST_ADMIN_ROLE = "admin"


def _mysql_kwargs(database: str) -> dict:
    return dict(
        host=settings.MYSQL_HOST, port=int(settings.MYSQL_PORT), user=settings.MYSQL_USER,
        password=settings.MYSQL_PASSWORD, database=database, charset="utf8mb4",
    )


def _open_prod_readonly():
    """The ONLY production connection: bypasses the tripwire and is READ ONLY at MySQL level."""
    conn = _REAL_PYMYSQL_CONNECT(**_mysql_kwargs(PROD_MYSQL_DB), autocommit=True)
    with conn.cursor() as cur:
        cur.execute("SET SESSION TRANSACTION READ ONLY")
        cur.execute("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
        cur.execute("SELECT @@session.transaction_read_only")
        assert cur.fetchone()[0] == 1, "production mirror session is not read-only"
    return conn


def _open_test():
    return pymysql.connect(**_mysql_kwargs(TEST_DB_NAME), autocommit=False)


def _columns(conn, schema: str, table: str):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s "
            "ORDER BY ORDINAL_POSITION", (schema, table),
        )
        return [r[0] for r in cur.fetchall()]


def _table_exists(conn, schema: str, table: str) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s", (schema, table))
        return cur.fetchone() is not None


def _count(conn, table: str) -> int:
    with conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM `{table}`")
        return int(cur.fetchone()[0])


def _copy_rows(prod, test, table: str, where: str = "", params=()) -> int:
    prod_cols = set(_columns(prod, PROD_MYSQL_DB, table))
    cols = [c for c in _columns(test, TEST_DB_NAME, table) if c in prod_cols]
    if not cols:
        return 0
    col_sql = ", ".join(f"`{c}`" for c in cols)
    insert_sql = f"INSERT INTO `{table}` ({col_sql}) VALUES ({', '.join(['%s'] * len(cols))})"
    copied = 0
    with prod.cursor(pymysql.cursors.SSCursor) as rc, test.cursor() as wc:
        rc.execute(f"SELECT {col_sql} FROM `{table}` {where}", params)
        while True:
            batch = rc.fetchmany(2000)
            if not batch:
                break
            wc.executemany(insert_sql, batch)
            copied += len(batch)
    test.commit()
    return copied


def _mirror_raw_tables(prod, test) -> None:
    with test.cursor() as cur:
        cur.execute(
            f"CREATE TABLE IF NOT EXISTS `{MIRROR_STATE_TABLE}` (tbl VARCHAR(64) PRIMARY KEY, src_rows BIGINT, "
            f"copied_at DATETIME DEFAULT CURRENT_TIMESTAMP)"
        )
    test.commit()
    force = os.getenv("TEST_MIRROR_REFRESH") == "1"
    for table in RAW_MIRROR_TABLES:
        if not _table_exists(prod, PROD_MYSQL_DB, table):
            continue
        src_rows = _count(prod, table)
        with test.cursor() as cur:
            cur.execute(f"SELECT src_rows FROM `{MIRROR_STATE_TABLE}` WHERE tbl=%s", (table,))
            state = cur.fetchone()
        fresh = (
            not force and state is not None and int(state[0]) == src_rows
            and _table_exists(test, TEST_DB_NAME, table) and _count(test, table) == src_rows
        )
        if fresh:
            continue
        with prod.cursor() as cur:
            cur.execute(f"SHOW CREATE TABLE `{table}`")
            ddl = cur.fetchone()[1]
        with test.cursor() as cur:
            cur.execute(f"DELETE FROM `{MIRROR_STATE_TABLE}` WHERE tbl=%s", (table,))
            cur.execute("SET FOREIGN_KEY_CHECKS=0")
            cur.execute(f"DROP TABLE IF EXISTS `{table}`")
            cur.execute(ddl)
        test.commit()
        t0 = time.time()
        n = _copy_rows(prod, test, table)
        with test.cursor() as cur:
            cur.execute(f"INSERT INTO `{MIRROR_STATE_TABLE}` (tbl, src_rows) VALUES (%s, %s)", (table, src_rows))
        test.commit()
        print(f"[test-isolation] mirrored {table}: {n} rows in {time.time() - t0:.1f}s")


def _apply_reference_id_migration() -> None:
    """The mirrored tables copy production's definition, which may predate this migration."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = ROOT_DIR / "database" / "alembic" / "versions" / "c5d8e2f0b713_reference_id_auto_increment.py"
    spec = importlib.util.spec_from_file_location("_reference_id_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine(settings.DATABASE_URL.replace("+aiomysql", "+pymysql"), poolclass=NullPool)
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration.upgrade()
    engine.dispose()


def _reset_orm_schema_and_mirror(prod, test) -> None:
    sync_url = make_url(TEST_ENGINE_URL).set(drivername="mysql+pymysql")
    sync_engine = create_engine(sync_url, poolclass=NullPool)
    assert sync_engine.url.database == TEST_DB_NAME
    try:
        with sync_engine.begin() as conn:
            conn.exec_driver_sql("SET FOREIGN_KEY_CHECKS=0")
            Base.metadata.drop_all(conn)
            conn.exec_driver_sql("SET FOREIGN_KEY_CHECKS=1")
        Base.metadata.create_all(sync_engine)

        with test.cursor() as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for table in Base.metadata.sorted_tables:
            name = table.name
            if name in ORM_REFERENCE_TABLES and _table_exists(prod, PROD_MYSQL_DB, name):
                _copy_rows(prod, test, name)
        # Upcoming flights only (flights table is ~480 MB in production) + their fares
        n_fl = _copy_rows(
            prod, test, "flights",
            "WHERE departure_time >= UTC_TIMESTAMP() - INTERVAL 1 DAY "
            "AND departure_time < UTC_TIMESTAMP() + INTERVAL %s DAY", (FLIGHT_DAYS,),
        )
        _copy_rows(
            prod, test, "flight_fares",
            "WHERE flight_id IN (SELECT id FROM flights WHERE departure_time >= UTC_TIMESTAMP() - INTERVAL 1 DAY "
            "AND departure_time < UTC_TIMESTAMP() + INTERVAL %s DAY)", (FLIGHT_DAYS,),
        )
        with test.cursor() as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS=1")
        test.commit()
        print(f"[test-isolation] ORM schema reset; mirrored reference tables + {n_fl} upcoming flights")

        # Minimal seeds historically relied on by API tests (only if absent from the mirror)
        with Session(sync_engine) as s:
            seeds = [
                (Airline, Airline.iata_code == "6E", lambda: Airline(iata_code="6E", name="IndiGo", country="India")),
                (Airport, Airport.iata_code == "DEL", lambda: Airport(iata_code="DEL", name="Indira Gandhi International Airport", city="Delhi", country="India")),
                (Airport, Airport.iata_code == "BOM", lambda: Airport(iata_code="BOM", name="Chhatrapati Shivaji Maharaj International Airport", city="Mumbai", country="India")),
                (RailwayStation, RailwayStation.station_code == "NDLS", lambda: RailwayStation(station_code="NDLS", name="New Delhi", city="Delhi", state="Delhi")),
                (RailwayStation, RailwayStation.station_code == "MMCT", lambda: RailwayStation(station_code="MMCT", name="Mumbai Central", city="Mumbai", state="Maharashtra")),
                (BusOperator, BusOperator.name == "Zingbus", lambda: BusOperator(name="Zingbus", rating=4.5)),
            ]
            for model, cond, factory in seeds:
                if s.scalar(select(model).where(cond).limit(1)) is None:
                    s.add(factory())
            s.commit()
    finally:
        sync_engine.dispose()


def _seed_test_admin() -> None:
    """Synthetic admin in the TEST schema (production admin rows/hashes are never copied)."""
    from flight_aggregator.services.auth_service import AuthService

    alphabet = string.ascii_letters + string.digits
    password = "Aa1" + "".join(secrets.choice(alphabet) for _ in range(29))
    AuthService.ensure_admin_users_table()
    AuthService.create_or_update_admin(
        username=TEST_ADMIN_USERNAME, plain_password=password, display_name="Pytest Admin", role=TEST_ADMIN_ROLE,
    )


def _reset_test_redis() -> None:
    try:
        import redis
    except ImportError:
        return
    client = redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=2)
    db_index = client.connection_pool.connection_kwargs.get("db", 0)
    assert db_index == TEST_REDIS_DB and db_index != PROD_REDIS_DB, f"refusing to flush Redis db {db_index}"
    try:
        client.flushdb()
    except (redis.exceptions.ConnectionError, redis.exceptions.TimeoutError):
        pass  # Redis down: app falls back to MemoryCache
    finally:
        client.close()


def pytest_sessionstart(session):
    assert_test_isolation()
    bootstrap = _REAL_PYMYSQL_CONNECT(**{k: v for k, v in _mysql_kwargs(PROD_MYSQL_DB).items() if k != "database"})
    try:
        with bootstrap.cursor() as cur:
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS `{TEST_DB_NAME}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
    finally:
        bootstrap.close()

    prod = _open_prod_readonly()
    test = _open_test()
    try:
        _mirror_raw_tables(prod, test)
        test.commit()  # an open transaction would block the ALTER TABLE below
        _apply_reference_id_migration()
        _reset_orm_schema_and_mirror(prod, test)
    finally:
        prod.close()
        test.close()
    _seed_test_admin()
    _reset_test_redis()


# --------------------------------------------------------------------------- #
# 5. Fixtures
# --------------------------------------------------------------------------- #
@pytest_asyncio.fixture(scope="session")
async def init_test_database():
    async def _override_get_db_session():
        async with TestSessionLocal() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db_session] = _override_get_db_session
    patched = [async_queue_mod, refresher_mod, train_svc_mod, bus_svc_mod, mm_svc_mod]
    originals = [m.AsyncSessionFactory for m in patched]
    for m in patched:
        m.AsyncSessionFactory = TestSessionLocal
    yield
    await get_job_queue().shutdown()
    for m, orig in zip(patched, originals):
        m.AsyncSessionFactory = orig
    app.dependency_overrides.pop(get_db_session, None)
    await test_engine.dispose()


@pytest_asyncio.fixture
async def db_session(init_test_database):
    async with TestSessionLocal() as session:
        yield session


@pytest_asyncio.fixture
async def client(init_test_database):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture
def auth_headers():
    keys = settings.valid_api_keys
    return {"X-API-Key": keys[0] if keys else "dev-api-key-123"}

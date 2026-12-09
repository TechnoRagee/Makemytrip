import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import pymysql
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

# Ensure paths for backend and database modules
root_dir = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root_dir / "backend" / "src"))
sys.path.insert(0, str(root_dir / "backend"))

from flight_aggregator.core.config import settings
import flight_aggregator.core.database as core_db
from flight_aggregator.core.database import Base, get_db_session
from flight_aggregator.models.aviation import Airline, Airport
from flight_aggregator.models.bus import BusOperator
from flight_aggregator.models.railway import RailwayStation
from flight_aggregator.api.app import app
from flight_aggregator.workers import get_job_queue
import flight_aggregator.workers.async_queue as async_queue_mod
import flight_aggregator.services.refresher_service as refresher_mod
import flight_aggregator.services.train_service as train_svc_mod
import flight_aggregator.services.bus_service as bus_svc_mod
import flight_aggregator.services.multimodal_service as mm_svc_mod

TEST_DB_NAME = os.getenv("TEST_MYSQL_DATABASE", "flight_aggregator_test")
if not TEST_DB_NAME.lower().endswith("_test"):
    raise RuntimeError(f"Refusing to use non-isolated database '{TEST_DB_NAME}' for tests.")

TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    f"mysql+aiomysql://{settings.MYSQL_USER}:{settings.MYSQL_PASSWORD}"
    f"@{settings.MYSQL_HOST}:{settings.MYSQL_PORT}/{TEST_DB_NAME}",
)

test_engine = create_async_engine(TEST_DATABASE_URL, echo=False, poolclass=NullPool)
TestSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


def _ensure_isolated_test_schema() -> None:
    conn = pymysql.connect(
        host=settings.MYSQL_HOST,
        port=int(settings.MYSQL_PORT),
        user=settings.MYSQL_USER,
        password=settings.MYSQL_PASSWORD,
        charset="utf8mb4",
        autocommit=True,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{TEST_DB_NAME}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    finally:
        conn.close()


@pytest_asyncio.fixture(scope="session")
async def init_test_database():
    _ensure_isolated_test_schema()
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Seed minimal reference catalog records into isolated test DB
    async with TestSessionLocal() as seed_session:
        seed_session.add_all([
            Airline(iata_code="6E", name="IndiGo", country="India"),
            Airport(iata_code="DEL", name="Indira Gandhi International Airport", city="Delhi", country="India"),
            Airport(iata_code="BOM", name="Chhatrapati Shivaji Maharaj International Airport", city="Mumbai", country="India"),
            RailwayStation(station_code="NDLS", name="New Delhi", city="Delhi", state="Delhi"),
            RailwayStation(station_code="MMCT", name="Mumbai Central", city="Mumbai", state="Maharashtra"),
            BusOperator(name="Zingbus", rating=4.5),
        ])
        await seed_session.commit()

    async def _override_get_db_session():
        async with TestSessionLocal() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db_session] = _override_get_db_session
    orig_core_factory = core_db.AsyncSessionFactory
    orig_queue_factory = async_queue_mod.AsyncSessionFactory
    orig_refresher_factory = refresher_mod.AsyncSessionFactory
    orig_train_factory = train_svc_mod.AsyncSessionFactory
    orig_bus_factory = bus_svc_mod.AsyncSessionFactory
    orig_mm_factory = mm_svc_mod.AsyncSessionFactory
    core_db.AsyncSessionFactory = TestSessionLocal
    async_queue_mod.AsyncSessionFactory = TestSessionLocal
    refresher_mod.AsyncSessionFactory = TestSessionLocal
    train_svc_mod.AsyncSessionFactory = TestSessionLocal
    bus_svc_mod.AsyncSessionFactory = TestSessionLocal
    mm_svc_mod.AsyncSessionFactory = TestSessionLocal
    yield
    await get_job_queue().shutdown()
    core_db.AsyncSessionFactory = orig_core_factory
    async_queue_mod.AsyncSessionFactory = orig_queue_factory
    refresher_mod.AsyncSessionFactory = orig_refresher_factory
    train_svc_mod.AsyncSessionFactory = orig_train_factory
    bus_svc_mod.AsyncSessionFactory = orig_bus_factory
    mm_svc_mod.AsyncSessionFactory = orig_mm_factory
    app.dependency_overrides.pop(get_db_session, None)
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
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

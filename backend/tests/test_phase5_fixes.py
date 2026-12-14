"""
Phase 5 regression tests: BE-09 (current-fare invalidation, blocking DB calls off the
event loop, bus stop order + batched stop queries) and INF-01b (real initial migration).

Everything runs against the isolated *_test MySQL schema (see conftest.py); the Alembic
test uses its own throwaway schema derived from the test schema name.
"""
import ast
import asyncio
import os
import subprocess
import sys
import threading
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "backend" / "src" / "flight_aggregator"


# --------------------------------------------------------------------------- #
# BE-09a - exactly one current fare per key; duplicates no longer crash ingestion
# --------------------------------------------------------------------------- #
async def _run(db_session, name):
    from flight_aggregator.models.search import CollectionRun, DataSource

    ds = (await db_session.execute(select(DataSource).where(DataSource.name == name))).scalar_one_or_none()
    if ds is None:
        ds = DataSource(name=name, source_type="TEST", confidence_score=1.0)
        db_session.add(ds)
        await db_session.flush()
    run = CollectionRun(data_source_id=ds.id, search_hash=name, status="RUNNING")
    db_session.add(run)
    await db_session.commit()
    return run.id


async def _max_current_per_key(db_session, model, key_cols, scope_col, scope_ids):
    rows = (await db_session.execute(
        select(*key_cols, func.count()).where(model.is_current == True, scope_col.in_(scope_ids)).group_by(*key_cols)  # noqa: E712
    )).all()
    return max((r[-1] for r in rows), default=0), len(rows)


@pytest.mark.asyncio
async def test_be09_bus_fares_single_current_even_with_existing_duplicates(db_session):
    from flight_aggregator.models.bus import BusFare, BusService
    from flight_aggregator.pipeline.bus_storage import BusStorage
    from flight_aggregator.schemas.bus import BusSearchRequest
    from flight_aggregator.sources.mock_bus_source import MockBusSource

    req = BusSearchRequest(origin="Pytestpur", destination="Fixtureganj", travel_date=date.today() + timedelta(days=40))
    records = await MockBusSource().collect(req)
    run_id = await _run(db_session, "pytest-be09-bus")

    # same records twice in ONE batch, then again in a second batch
    await BusStorage.process_and_store(db_session, records + records, "pytest-be09-bus", run_id)
    await db_session.commit()
    await BusStorage.process_and_store(db_session, records, "pytest-be09-bus", run_id)
    await db_session.commit()
    svc_ids = [s for (s,) in (await db_session.execute(
        select(BusService.id).where(BusService.origin_city == "Pytestpur"))).all()]
    assert svc_ids
    worst, keys = await _max_current_per_key(db_session, BusFare, (BusFare.service_id, BusFare.fare_type), BusFare.service_id, svc_ids)
    assert worst == 1 and keys == len(svc_ids)

    # a duplicate "current" fare (e.g. from a concurrent run) used to make
    # scalar_one_or_none() raise MultipleResultsFound and abort the whole collection
    f = (await db_session.execute(select(BusFare).where(BusFare.service_id == svc_ids[0], BusFare.is_current == True))).scalars().first()  # noqa: E712
    db_session.add(BusFare(service_id=f.service_id, fare_type=f.fare_type, base_fare=1, taxes=0, total_fare=1,
                           seats_available=1, window_seats_available=1, is_current=True))
    await db_session.commit()
    await BusStorage.process_and_store(db_session, records, "pytest-be09-bus", run_id)
    await db_session.commit()
    worst, _ = await _max_current_per_key(db_session, BusFare, (BusFare.service_id, BusFare.fare_type), BusFare.service_id, svc_ids)
    assert worst == 1


@pytest.mark.asyncio
async def test_be09_train_fares_single_current_even_with_existing_duplicates(db_session):
    from flight_aggregator.models.railway import TrainFare, TrainSchedule
    from flight_aggregator.pipeline.railway_storage import RailwayStorage
    from flight_aggregator.schemas.railway import TrainSearchRequest
    from flight_aggregator.sources.mock_railway_source import MockRailwaySource

    day = date.today() + timedelta(days=41)
    req = TrainSearchRequest(origin="NDLS", destination="MMCT", travel_date=day)
    records = await MockRailwaySource().collect(req)
    run_id = await _run(db_session, "pytest-be09-rail")

    await RailwayStorage.process_and_store(db_session, records + records, "pytest-be09-rail", run_id)
    await db_session.commit()
    await RailwayStorage.process_and_store(db_session, records, "pytest-be09-rail", run_id)
    await db_session.commit()
    sched_ids = [s for (s,) in (await db_session.execute(
        select(TrainSchedule.id).where(func.date(TrainSchedule.departure_time) == day))).all()]
    assert sched_ids
    key = (TrainFare.schedule_id, TrainFare.travel_class, TrainFare.quota)
    worst, keys = await _max_current_per_key(db_session, TrainFare, key, TrainFare.schedule_id, sched_ids)
    assert worst == 1 and keys > 0

    f = (await db_session.execute(select(TrainFare).where(TrainFare.schedule_id.in_(sched_ids), TrainFare.is_current == True))).scalars().first()  # noqa: E712
    db_session.add(TrainFare(schedule_id=f.schedule_id, travel_class=f.travel_class, quota=f.quota, base_fare=1, taxes=0,
                             total_fare=1, availability_status="AVAILABLE-1", is_current=True))
    await db_session.commit()
    await RailwayStorage.process_and_store(db_session, records, "pytest-be09-rail", run_id)
    await db_session.commit()
    worst, _ = await _max_current_per_key(db_session, TrainFare, key, TrainFare.schedule_id, sched_ids)
    assert worst == 1


@pytest.mark.asyncio
async def test_be09_flight_fares_single_current_and_duplicates_healed(db_session):
    from flight_aggregator.models.fare import FlightFare
    from flight_aggregator.models.flight import Flight
    from flight_aggregator.pipeline.storage import PipelineStorage
    from flight_aggregator.schemas.raw import RawCollectionBatch, RawFlightItem

    day = date.today() + timedelta(days=95)
    run_id = await _run(db_session, "pytest-be09-flight")

    def batch(price):
        items = [RawFlightItem(source_airline="6E", source_flight_no="6E-9951", source_origin="DEL", source_dest="BOM",
                               source_dep_time=f"{day} 10:00:00", source_arr_time=f"{day} 12:10:00", source_price=price)]
        return RawCollectionBatch(source_name="pytest-be09-flight", search_params={"search_hash": f"pytest-be09-{price}"},
                                  checksum=f"pytest-be09-{price}", raw_records=items)

    for price in (5000.0, 5100.0):
        await PipelineStorage.process_and_store_batch(db_session, batch(price), run_id)
        await db_session.commit()
    flight_ids = [i for (i,) in (await db_session.execute(select(Flight.id).where(Flight.flight_number == "6E-9951"))).all()]
    assert flight_ids
    key = (FlightFare.flight_id, FlightFare.fare_class_id)
    worst, _ = await _max_current_per_key(db_session, FlightFare, key, FlightFare.flight_id, flight_ids)
    assert worst == 1

    f = (await db_session.execute(select(FlightFare).where(FlightFare.flight_id.in_(flight_ids), FlightFare.is_current == True))).scalars().first()  # noqa: E712
    db_session.add(FlightFare(flight_id=f.flight_id, fare_class_id=f.fare_class_id, base_fare=1, taxes=0, total_fare=1,
                              currency="INR", is_current=True))
    await db_session.commit()
    await PipelineStorage.process_and_store_batch(db_session, batch(5200.0), run_id)
    await db_session.commit()
    worst, _ = await _max_current_per_key(db_session, FlightFare, key, FlightFare.flight_id, flight_ids)
    assert worst == 1
    current = (await db_session.execute(select(FlightFare.total_fare).where(
        FlightFare.flight_id.in_(flight_ids), FlightFare.is_current == True))).scalars().all()  # noqa: E712
    assert [round(float(x)) for x in current] == [5200]


# --------------------------------------------------------------------------- #
# BE-09b - no blocking pymysql call runs directly on the event loop
# --------------------------------------------------------------------------- #
def _blocking_calls_in_async_code():
    """Static scan (same logic as the audit): sync functions that reach get_db_connection,
    called inside `async def` bodies without run_in_threadpool/to_thread/run_in_executor."""
    seeds, offload = {"get_db_connection", "connect"}, {"run_in_threadpool", "to_thread", "run_in_executor"}
    defs, calls_of, by_simple = {}, defaultdict(set), defaultdict(set)

    def callee(c):
        return c.func.id if isinstance(c.func, ast.Name) else (c.func.attr if isinstance(c.func, ast.Attribute) else None)

    for py in PKG.rglob("*.py"):
        if "__pycache__" in py.parts:
            continue
        tree, stack = ast.parse(py.read_text(encoding="utf-8")), []

        class V(ast.NodeVisitor):
            def _fn(self, node, is_async):
                q = ".".join([py.stem] + stack + [node.name])
                defs[q] = (py, node, is_async)
                by_simple[node.name].add(q)
                calls_of[q] |= {callee(s) for s in ast.walk(node) if isinstance(s, ast.Call)} - {None}
                stack.append(node.name); self.generic_visit(node); stack.pop()

            def visit_FunctionDef(self, n): self._fn(n, False)
            def visit_AsyncFunctionDef(self, n): self._fn(n, True)
            def visit_ClassDef(self, n): stack.append(n.name); self.generic_visit(n); stack.pop()
        V().visit(tree)

    blocking, changed = set(), True
    while changed:
        changed = False
        for q, (_, _, is_async) in defs.items():
            if is_async or q in blocking:
                continue
            if calls_of[q] & seeds or any(t in blocking for n in calls_of[q] for t in by_simple.get(n, ())):
                blocking.add(q); changed = True
    names = {q.rsplit(".", 1)[1] for q in blocking} - {"connect"}
    found = set()
    for q, (py, node, is_async) in defs.items():
        if not is_async:
            continue
        skip = set()
        for s in ast.walk(node):
            if isinstance(s, ast.Call) and callee(s) in offload:
                for a in list(s.args) + [k.value for k in s.keywords]:
                    skip |= {id(i) for i in ast.walk(a)}
            if s is not node and isinstance(s, (ast.FunctionDef, ast.Lambda)):
                skip |= {id(i) for i in ast.walk(s)}
        for s in ast.walk(node):
            if isinstance(s, ast.Call) and id(s) not in skip and (callee(s) in names or callee(s) == "get_db_connection"):
                found.add((py.relative_to(PKG).as_posix(), q, callee(s)))
    return found


def test_be09_no_blocking_db_calls_on_event_loop():
    found = _blocking_calls_in_async_code()
    # IntracityBusExtractor.get_all_routes() returns an in-memory list; it only shares a name
    # with DTCBusService.get_all_routes (pymysql).
    allowed = {("sources/intracity_bus_extractor.py", "intracity_bus_extractor.IntracityBusExtractor.populate_database", "get_all_routes")}
    assert found - allowed == set(), sorted(found - allowed)


@pytest.mark.asyncio
async def test_be09_auth_audit_writes_run_off_the_event_loop(monkeypatch):
    from fastapi import HTTPException
    from flight_aggregator.core import security
    from flight_aggregator.services.audit_service import AuditService

    seen = []
    loop_thread = threading.current_thread()
    monkeypatch.setattr(AuditService, "safe_log_event", staticmethod(lambda **kw: seen.append((kw["action"], threading.current_thread()))))

    for kwargs in ({"api_key": "definitely-not-valid", "bearer": None}, {"api_key": None, "bearer": None}):
        with pytest.raises(HTTPException) as exc:
            await security.get_api_key_or_token(**kwargs)
        assert exc.value.status_code == 401
    assert [a for a, _ in seen] == ["INVALID_API_KEY", "UNAUTHORIZED_ACCESS"]
    assert all(t is not loop_thread for _, t in seen), "audit write ran on the event-loop thread"


@pytest.mark.asyncio
async def test_be09_rate_limit_audit_runs_off_the_event_loop(monkeypatch):
    from flight_aggregator.api.middleware import rate_limit as rl
    from flight_aggregator.services.audit_service import AuditService
    from starlette.applications import Starlette
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route
    from httpx import ASGITransport, AsyncClient

    seen = []
    loop_thread = threading.current_thread()
    monkeypatch.setattr(AuditService, "log_event", staticmethod(lambda **kw: seen.append(threading.current_thread())))
    # limit 0 => every request is over the limit (Phase 1 semantics), forcing the audit path
    monkeypatch.setattr(rl, "_resolve_route_policy", lambda path, method, base: ("", 0))
    monkeypatch.setattr(rl.settings, "RATE_LIMIT_ENABLED", True)

    app = Starlette(routes=[Route("/api/v1/x", lambda r: PlainTextResponse("ok"))])
    mw = rl.RateLimitMiddleware(app)

    async def no_redis(*a, **k):
        return None
    monkeypatch.setattr(mw, "_check_redis_limit", no_redis)
    async with AsyncClient(transport=ASGITransport(app=mw), base_url="http://t") as c:
        r = await c.get("/api/v1/x")
    assert r.status_code == 429
    assert seen and all(t is not loop_thread for t in seen), "rate-limit audit write ran on the event-loop thread"


# --------------------------------------------------------------------------- #
# BE-09c - bus stops ordered by stop_seq; stop lookups batched (no N+1)
# --------------------------------------------------------------------------- #
CITY = "Pytestville"


@pytest.fixture
def pytest_bus_routes():
    from flight_aggregator.services.dtc_bus_service import DTCBusService

    buses = [f"PYQ {n}" for n in ("7", "7A", "7B", "7C", "7D", "7E")]
    stops = ["Pyt Alpha", "Pyt Bravo", "Pyt Charlie", "Pyt Delta"]
    conn = DTCBusService.get_connection()
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM bus_route_info WHERE city = ?", (CITY,))
        cur.execute("DELETE FROM bus_info WHERE city = ?", (CITY,))
        rid = 990_000_000
        for i, b in enumerate(buses):
            cur.execute("INSERT INTO bus_info (id, bus_no, origin_stationname, destination_stationname, slug, city) VALUES (?, ?, ?, ?, ?, ?)",
                        (990_000_000 + i, b, stops[0], stops[-1], b.lower().replace(" ", "-"), CITY))
            # ids deliberately run opposite to stop_seq: id order would list the route backwards
            for seq, name in enumerate(stops, start=1):
                rid += 1
                cur.execute("INSERT INTO bus_route_info (id, bus_no, origin_stationname, destination_stationname, station_between, stop_seq, lat, `long`, city) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (990_100_000 - rid, b, stops[0], stops[-1], name, seq, "28.6", "77.2", CITY))
        conn.commit()
        yield buses, stops
    finally:
        cur.execute("DELETE FROM bus_route_info WHERE city = ?", (CITY,))
        cur.execute("DELETE FROM bus_info WHERE city = ?", (CITY,))
        conn.commit()
        conn.close()


class _CountingConn:
    def __init__(self, real, counter):
        self._real, self._counter = real, counter

    def cursor(self):
        cur, counter = self._real.cursor(), self._counter

        class C:
            def execute(self, *a, **k):
                counter.append(a[0])
                return cur.execute(*a, **k)

            def __getattr__(self, n):
                return getattr(cur, n)
        return C()

    def __getattr__(self, n):
        return getattr(self._real, n)


def _counted(monkeypatch):
    from flight_aggregator.services.dtc_bus_service import DTCBusService
    real = DTCBusService.get_connection
    counter = []
    monkeypatch.setattr(DTCBusService, "get_connection", staticmethod(lambda: _CountingConn(real(), counter)))
    return counter


def test_be09_route_details_stops_in_published_order_with_constant_queries(pytest_bus_routes, monkeypatch):
    from flight_aggregator.services.dtc_bus_service import DTCBusService
    buses, stops = pytest_bus_routes
    counter = _counted(monkeypatch)
    d = DTCBusService.get_route_details("PYQ 7", city=CITY)
    assert d is not None and len(d["routes"]) == len(buses)
    for r in d["routes"]:
        assert [s["station"] for s in r["stops"]] == stops
        assert [s["sequence"] for s in r["stops"]] == [1, 2, 3, 4]
    stop_queries = [q for q in counter if "FROM bus_route_info" in q]
    assert len(stop_queries) == 1, f"{len(stop_queries)} stop queries for {len(buses)} variants (N+1)"


def test_be09_buses_between_ordered_and_batched(pytest_bus_routes, monkeypatch):
    from flight_aggregator.services.dtc_bus_service import DTCBusService
    buses, stops = pytest_bus_routes
    counter = _counted(monkeypatch)
    res = DTCBusService.find_buses_between("Pyt Bravo", "Pyt Delta", city=CITY)
    assert res["total_buses"] == len(buses)
    for b in res["matching_buses"]:
        assert [s["station"] for s in b["stops"]] == stops
        assert b["origin"] == stops[0] and b["slug"].startswith("pyq-")
    per_bus = [q for q in counter if "bus_no = ?" in q]
    assert per_bus == [], "per-bus queries remain"
    # one batched info query and one batched stops query, however many buses matched
    assert len([q for q in counter if "FROM bus_info" in q and "bus_no IN" in q and "ORDER BY id" in q]) == 1
    assert len([q for q in counter if "FROM bus_route_info" in q and "stop_seq" in q]) == 1


# --------------------------------------------------------------------------- #
# INF-01b - the initial migration builds the full schema
# --------------------------------------------------------------------------- #
def test_inf01b_revision_chain_preserved():
    vdir = ROOT / "database" / "alembic" / "versions"
    init = (vdir / "f4adf392d46f_initial_schema.py").read_text(encoding="utf-8")
    nxt = (vdir / "a7b3c9d1e402_admin_and_audit_tables.py").read_text(encoding="utf-8")
    assert "revision: str = 'f4adf392d46f'" in init and "down_revision: Union[str, None] = None" in init
    assert 'down_revision: Union[str, None] = "f4adf392d46f"' in nxt
    assert init.count("op.create_table(") == 25 and init.count("op.drop_table(") == 25


def test_inf01b_upgrade_builds_model_schema_and_downgrade_reverses(init_test_database):
    import pymysql
    from flight_aggregator.core.config import settings
    from flight_aggregator.core.database import Base
    import flight_aggregator.models  # noqa: F401

    assert settings.MYSQL_DATABASE.endswith("_test")
    scratch = f"{settings.MYSQL_DATABASE}_alembic"
    # connect via the test schema (the isolation tripwire rejects schema-less connections)
    raw = pymysql.connect(host=settings.MYSQL_HOST, port=int(settings.MYSQL_PORT), user=settings.MYSQL_USER,
                          password=settings.MYSQL_PASSWORD, database=settings.MYSQL_DATABASE, autocommit=True)
    url = f"mysql+pymysql://{settings.MYSQL_USER}:{settings.MYSQL_PASSWORD}@{settings.MYSQL_HOST}:{settings.MYSQL_PORT}/{scratch}"

    def alembic(*args):
        env = dict(os.environ, MYSQL_DATABASE=scratch, APP_ENV="development",
                   DATABASE_URL=url.replace("+pymysql", "+aiomysql"), PYTHONPATH=str(ROOT / "backend" / "src"))
        p = subprocess.run([sys.executable, "-m", "alembic", "-c", "alembic.ini", *args], cwd=ROOT / "database",
                           env=env, capture_output=True, text=True, timeout=180)
        assert p.returncode == 0, (p.stdout + p.stderr)[-2000:]

    def tables():
        with raw.cursor() as cur:
            cur.execute(f"SHOW TABLES FROM `{scratch}`")
            return {r[0] for r in cur.fetchall()}

    try:
        with raw.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS `{scratch}`")
            cur.execute(f"CREATE DATABASE `{scratch}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        alembic("upgrade", "head")
        assert set(Base.metadata.tables) <= tables()
        # Compare in a subprocess: in-process connections are limited to the *_test schema.
        code = (
            "import sys; from sqlalchemy import create_engine; from alembic.migration import MigrationContext; "
            "from alembic.autogenerate import compare_metadata; from flight_aggregator.core.database import Base; "
            "import flight_aggregator.models; e = create_engine(sys.argv[1]); c = e.connect(); "
            "d = compare_metadata(MigrationContext.configure(c, opts={'compare_type': True}), Base.metadata); "
            "print('DIFF', len(d)); [print(x) for x in d]"
        )
        p = subprocess.run([sys.executable, "-c", code, url], capture_output=True, text=True, timeout=120,
                           env=dict(os.environ, PYTHONPATH=str(ROOT / "backend" / "src"), MYSQL_DATABASE=scratch))
        assert "DIFF 0" in p.stdout, (p.stdout + p.stderr)[-2000:]
        alembic("downgrade", "base")
        assert not (set(Base.metadata.tables) & tables())
    finally:
        with raw.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS `{scratch}`")
        raw.close()

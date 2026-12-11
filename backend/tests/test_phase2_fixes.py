"""
Regression tests for Phase 2 of Developer_Pending_Fixes_Report.pdf:
BE-04 (validation -> 422), BE-07 (timestamp validation), BE-06a (task-scoped engine),
BE-08c (replace import is all-or-nothing).

All database work happens in the isolated *_test schema (see conftest.py).
"""

import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from httpx import AsyncClient
from pydantic import BaseModel, Field

FUTURE = (date.today() + timedelta(days=2)).isoformat()


# --------------------------------------------------------------------------- #
# BE-04 - invalid user input -> 422 (not 500); internal errors stay 500
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
@pytest.mark.parametrize("bad_qs", [
    "max_stops=abc",
    "max_stops=9",          # le=3
    "max_price=-5",         # gt=0
    "max_price=cheap",
    "return_date=not-a-date",
])
async def test_be04_flight_search_invalid_params_return_422(client: AsyncClient, auth_headers, bad_qs):
    res = await client.get(
        f"/flights/search?origin=DEL&destination=BOM&departure_date={FUTURE}&{bad_qs}", headers=auth_headers
    )
    assert res.status_code == 422, res.text
    body = res.json()
    assert isinstance(body.get("detail"), list) and body["detail"]
    assert body["detail"][0]["loc"][0] == "query"


@pytest.mark.asyncio
@pytest.mark.parametrize("null_like", ["null", "undefined", "None", ""])
async def test_be04_frontend_null_strings_still_accepted(client: AsyncClient, auth_headers, null_like):
    res = await client.get(
        f"/flights/search?origin=DEL&destination=BOM&departure_date={FUTURE}"
        f"&max_stops={null_like}&max_price={null_like}&return_date={null_like}",
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text


@pytest.mark.asyncio
async def test_be04_multimodal_invalid_location_returns_422(client: AsyncClient, auth_headers):
    res = await client.get(f"/trips/search?origin=AB&destination=Mumbai&travel_date={FUTURE}", headers=auth_headers)
    assert res.status_code == 422, res.text


def test_be04_build_request_model_raises_request_validation_error():
    from fastapi.exceptions import RequestValidationError
    from flight_aggregator.schemas.request_builder import build_request_model
    from flight_aggregator.schemas.search import FlightSearchRequest

    with pytest.raises(RequestValidationError) as exc:
        build_request_model(FlightSearchRequest, origin="DEL", destination="BOM", departure_date="x")
    errs = exc.value.errors()
    assert errs[0]["loc"] == ("query", "departure_date")
    assert "input" not in errs[0] and "ctx" not in errs[0]  # no raw user input echoed


def test_be04_internal_validation_error_is_still_a_500():
    """A pydantic ValidationError from server code must NOT be disguised as a client 422."""
    from flight_aggregator.api.app import create_app

    class Internal(BaseModel):
        n: int = Field(..., gt=0)

    app = create_app()

    @app.get("/__pytest_internal_validation_error")
    async def _boom():
        Internal(n=-1)  # raises pydantic.ValidationError inside server code

    with TestClient(app, raise_server_exceptions=False) as c:
        res = c.get("/__pytest_internal_validation_error")
    assert res.status_code == 500


# --------------------------------------------------------------------------- #
# BE-07 - missing/unparseable timestamps make a raw flight invalid
# --------------------------------------------------------------------------- #
def _raw(**kw):
    from flight_aggregator.schemas.raw import RawFlightItem

    base = dict(
        source_flight_no="6E-201", source_origin="DEL", source_dest="BOM", source_price=4999.0,
        source_dep_time="2026-12-20 06:00:00", source_arr_time="2026-12-20 08:10:00", source_airline="6E",
    )
    base.update(kw)
    return RawFlightItem(**base)


def test_be07_valid_timestamps_pass():
    from flight_aggregator.pipeline.validator import validate_raw_flight

    assert validate_raw_flight(_raw()).is_valid is True


@pytest.mark.parametrize("dep,arr", [(None, "2026-12-20 08:10:00"), ("2026-12-20 06:00:00", None), ("", "")])
def test_be07_missing_timestamps_invalid(dep, arr):
    from flight_aggregator.pipeline.validator import validate_raw_flight

    res = validate_raw_flight(_raw(source_dep_time=dep, source_arr_time=arr))
    assert res.is_valid is False
    assert any("Missing departure or arrival timestamp" in e for e in res.errors)


@pytest.mark.parametrize("dep", ["tomorrow morning", "25:99", "2026-13-45 10:00", "06:00"])
def test_be07_unparseable_timestamps_invalid(dep):
    # "06:00" has no date: storage calls the normalizer without ref_date, so it would
    # silently become "now" - it must be rejected instead.
    from flight_aggregator.pipeline.validator import validate_raw_flight

    res = validate_raw_flight(_raw(source_dep_time=dep))
    assert res.is_valid is False
    assert any("Unparseable" in e for e in res.errors)


def test_be07_parse_strict_and_lenient_normalizer():
    from flight_aggregator.pipeline.normalizer import normalize_datetime_to_utc, parse_datetime_strict

    assert parse_datetime_strict(None) is None
    assert parse_datetime_strict("garbage") is None
    ist = parse_datetime_strict("2026-12-20 06:00:00")
    assert ist == datetime(2026, 12, 20, 0, 30, tzinfo=timezone.utc)  # IST -> UTC unchanged
    # Lenient normalizer keeps its documented fallback for callers that skip validation
    before = datetime.now(timezone.utc)
    assert normalize_datetime_to_utc("garbage") >= before


# --------------------------------------------------------------------------- #
# BE-07 - "IST everywhere": schedule times are stored as naive IST wall-clock time
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("raw,expected", [
    ("2026-12-20 02:15:00", datetime(2026, 12, 20, 2, 15)),          # naive input = IST
    ("2026-12-20 23:50:00", datetime(2026, 12, 20, 23, 50)),
    ("2026-12-19T20:45:00Z", datetime(2026, 12, 20, 2, 15)),          # aware UTC -> IST
    ("2026-12-20T02:15:00+05:30", datetime(2026, 12, 20, 2, 15)),     # aware IST unchanged
    (datetime(2026, 12, 20, 2, 15), datetime(2026, 12, 20, 2, 15)),   # naive datetime = IST
])
def test_be07_normalize_to_ist_naive(raw, expected):
    from flight_aggregator.pipeline.normalizer import normalize_datetime_to_ist_naive

    got = normalize_datetime_to_ist_naive(raw)
    assert got == expected and got.tzinfo is None


@pytest.mark.parametrize("module", ["storage", "bus_storage", "railway_storage"])
def test_be07_all_pipelines_store_ist_not_utc(module):
    import importlib
    import inspect

    src = inspect.getsource(importlib.import_module(f"flight_aggregator.pipeline.{module}"))
    assert "normalize_datetime_to_ist_naive" in src
    assert "normalize_datetime_to_utc" not in src


@pytest.mark.asyncio
async def test_be07_early_morning_ist_flight_found_on_its_own_date(db_session):
    """
    Regression for the reported symptom: a 02:15 IST departure (20:45 UTC the previous
    day) was stored in UTC and fell outside the requested day's window. It must now be
    stored as 02:15 on its IST date and returned by a search for that date.
    """
    from flight_aggregator.models.search import CollectionRun, DataSource
    from flight_aggregator.pipeline.storage import PipelineStorage
    from flight_aggregator.schemas.raw import RawCollectionBatch, RawFlightItem
    from flight_aggregator.schemas.search import FlightSearchRequest
    from flight_aggregator.services.flight_service import FlightService
    from sqlalchemy import select

    day = date.today() + timedelta(days=90)
    ds = (await db_session.execute(select(DataSource).where(DataSource.name == "pytest-ist"))).scalar_one_or_none()
    if ds is None:
        ds = DataSource(name="pytest-ist", source_type="TEST", confidence_score=1.0)
        db_session.add(ds)
        await db_session.flush()
    run = CollectionRun(data_source_id=ds.id, search_hash="pytest-ist", status="RUNNING")
    db_session.add(run)
    await db_session.commit()

    def item(no, dep, arr):
        return RawFlightItem(
            source_airline="6E", source_flight_no=no, source_origin="DEL", source_dest="BOM",
            source_dep_time=f"{day} {dep}", source_arr_time=f"{day} {arr}", source_price=4321.0,
        )

    batch = RawCollectionBatch(
        source_name="pytest-ist", search_params={"search_hash": "pytest-ist"}, checksum="pytest-ist",
        raw_records=[item("6E-9901", "02:15:00", "04:20:00"), item("6E-9902", "23:50:00", "23:59:00")],
    )
    persisted, rejected = await PipelineStorage.process_and_store_batch(db_session, batch, run.id)
    await db_session.commit()
    assert persisted == 2 and rejected == 0

    found = await FlightService._query_database_flights(
        db_session, FlightSearchRequest(origin="DEL", destination="BOM", departure_date=day)
    )
    by_no = {f.flight_number: f.departure_time for f in found}
    assert "6E-9901" in by_no and "6E-9902" in by_no, sorted(by_no)
    assert by_no["6E-9901"].replace(tzinfo=None) == datetime(day.year, day.month, day.day, 2, 15)
    assert by_no["6E-9902"].replace(tzinfo=None) == datetime(day.year, day.month, day.day, 23, 50)


# --------------------------------------------------------------------------- #
# BE-06a - task-scoped engine works across consecutive fresh event loops (Celery)
# --------------------------------------------------------------------------- #
def test_be06a_collection_jobs_on_consecutive_event_loops():
    from flight_aggregator.schemas.search import FlightSearchRequest
    from flight_aggregator.workers.celery_app import run_collection_job_with_scoped_engine

    results = []
    for i in range(3):  # each asyncio.run() = a new loop, exactly like Celery tasks
        req = FlightSearchRequest(
            origin="DEL", destination="BOM", departure_date=date.today() + timedelta(days=30 + i)
        )
        results.append(asyncio.run(run_collection_job_with_scoped_engine(f"pytest-job-{i}", req, "mock")))
    assert len(results) == 3


def test_be06a_job_queue_uses_injected_session_factory():
    from flight_aggregator.workers.async_queue import AsyncIOJobQueue

    calls = []

    class _Factory:
        def __call__(self):
            calls.append(1)
            raise RuntimeError("factory used")

    q = AsyncIOJobQueue(concurrency=1, session_factory=_Factory())
    with pytest.raises(RuntimeError, match="factory used"):
        q._new_session()
    assert calls == [1]


# --------------------------------------------------------------------------- #
# BE-08c - replace import is all-or-nothing (existing rows untouched on any bad row)
# --------------------------------------------------------------------------- #
def _hotels_fingerprint():
    from flight_aggregator.core.db_helper import get_db_connection

    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT DATABASE() AS db")
        row = cur.fetchone()
        assert (row["db"] if isinstance(row, dict) else row[0]).endswith("_test")
        cur.execute("SELECT COUNT(*) AS n FROM hotels")
        r = cur.fetchone()
        n = r["n"] if isinstance(r, dict) else r[0]
        cur.execute("CHECKSUM TABLE hotels EXTENDED")
        r = cur.fetchone()
        chk = r["Checksum"] if isinstance(r, dict) else r[1]
    return n, chk


@pytest.fixture
def admin_override():
    from flight_aggregator.api.app import app
    from flight_aggregator.api.dependencies import require_admin_user

    app.dependency_overrides[require_admin_user] = lambda: {"id": 999, "username": "pytest-admin", "role": "admin"}
    yield
    app.dependency_overrides.pop(require_admin_user, None)


@pytest.mark.asyncio
async def test_be08c_replace_with_one_bad_row_changes_nothing(client: AsyncClient, admin_override):
    before = _hotels_fingerprint()
    assert before[0] > 0
    # Row 2 is genuinely un-importable: its name exceeds the column length, which MySQL strict
    # mode rejects ("Data too long"). (An empty name is NOT invalid: the importer derives one.)
    too_long = ("X" * 5000).encode()
    csv = b"name,city,state\nPytest Good Hotel,Agra,Uttar Pradesh\n" + too_long + b",Agra,Uttar Pradesh\n"
    res = await client.post(
        "/api/v1/admin/upload/hotels",
        files={"file": ("hotels.csv", csv, "text/csv")},
        data={"mode": "replace"},
        headers={"Origin": "http://test"},
    )
    assert res.status_code == 400, res.text
    assert "rolled back" in res.json()["detail"] and "existing data left unchanged" in res.json()["detail"]
    assert _hotels_fingerprint() == before  # every existing hotel row still there, byte-for-byte


@pytest.mark.asyncio
async def test_be08c_replace_with_all_valid_rows_succeeds(client: AsyncClient, admin_override):
    from flight_aggregator.core.db_helper import get_db_connection

    with get_db_connection() as conn:  # backup inside the TEST schema
        cur = conn.cursor()
        cur.execute("DROP TABLE IF EXISTS hotels__pytest_bak")
        cur.execute("CREATE TABLE hotels__pytest_bak LIKE hotels")
        cur.execute("INSERT INTO hotels__pytest_bak SELECT * FROM hotels")
        conn.commit()
    before = _hotels_fingerprint()
    try:
        csv = b"name,city,state\nPytest Hotel One,Agra,Uttar Pradesh\nPytest Hotel Two,Jaipur,Rajasthan\n"
        res = await client.post(
            "/api/v1/admin/upload/hotels",
            files={"file": ("hotels.csv", csv, "text/csv")},
            data={"mode": "replace"},
            headers={"Origin": "http://test"},
        )
        assert res.status_code == 200, res.text
        assert res.json()["inserted"] == 2
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT name FROM hotels ORDER BY name")
            names = [r["name"] if isinstance(r, dict) else r[0] for r in cur.fetchall()]
        assert names == ["Pytest Hotel One", "Pytest Hotel Two"]
    finally:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM hotels")
            cur.execute("INSERT INTO hotels SELECT * FROM hotels__pytest_bak")
            cur.execute("DROP TABLE hotels__pytest_bak")
            conn.commit()
    assert _hotels_fingerprint() == before

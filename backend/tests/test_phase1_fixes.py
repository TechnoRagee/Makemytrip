"""
Regression tests for Phase 1 of Developer_Pending_Fixes_Report.pdf.

One test (or group) per fixed issue: SEC-02, SEC-07, BE-01, BE-02, BE-03,
BE-05, BE-06b, BE-08b, FE-02, FE-03, INF-01a.
"""

import ast
import time
from datetime import date
from pathlib import Path

import pytest
from httpx import AsyncClient
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "backend" / "src" / "flight_aggregator"


@pytest.fixture(autouse=True)
def _isolated_memory_cache():
    """
    Keep these tests off the process-wide cache singleton.

    With CACHE_BACKEND=redis the singleton is one RedisCache whose connection pool gets
    shared across event loops (pytest's loop and TestClient loops used by other test
    modules), which can hang loop shutdown on Windows. It is also the LIVE Redis DB.
    A fresh MemoryCache per test avoids both: no cross-loop sockets, no live writes.
    """
    import flight_aggregator.cache as cache_mod
    from flight_aggregator.cache.memory_cache import MemoryCache

    original = cache_mod._cache_instance
    cache_mod._cache_instance = MemoryCache()
    try:
        yield
    finally:
        cache_mod._cache_instance = original


# --------------------------------------------------------------------------- #
# SEC-02 - rate limiter must not IndexError when limit <= 0
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("limit", [0, -1])
def test_sec02_memory_rate_limit_non_positive_limit_blocks_without_crash(limit):
    from flight_aggregator.api.middleware.rate_limit import RateLimitMiddleware

    mw = RateLimitMiddleware(app=lambda *a, **k: None)
    now = time.time()
    # New bucket (existing is None) and empty timestamps -> previously IndexError
    blocked, count, oldest = mw._check_memory_limit("bucket-new", now, now - 60, limit)
    assert blocked is True
    assert count == 0
    assert oldest == now


def test_sec02_memory_rate_limit_normal_behaviour_unchanged():
    from flight_aggregator.api.middleware.rate_limit import RateLimitMiddleware

    mw = RateLimitMiddleware(app=lambda *a, **k: None)
    now = time.time()
    results = [mw._check_memory_limit("bucket-n", now + i * 0.001, now - 60, 3)[0] for i in range(4)]
    assert results == [False, False, False, True]


# --------------------------------------------------------------------------- #
# SEC-07 - formula injection after leading whitespace incl. "-"
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("val", [" -1+1", "\n-cmd|' /C calc'!A0", "  =SUM(A1)", "\t+1", " @x", "-2", "=1"])
def test_sec07_neutralizes_leading_formula_chars(val):
    from flight_aggregator.core.security import neutralize_spreadsheet_cell

    assert neutralize_spreadsheet_cell(val) == "'" + val


@pytest.mark.parametrize("val", ["Delhi", "123", " plain text", "a-b", None, 42])
def test_sec07_leaves_safe_values_untouched(val):
    from flight_aggregator.core.security import neutralize_spreadsheet_cell

    assert neutralize_spreadsheet_cell(val) == val


# --------------------------------------------------------------------------- #
# BE-01 - filters must be part of the flight search cache key
# --------------------------------------------------------------------------- #
def _req(**kw):
    from flight_aggregator.schemas.search import FlightSearchRequest

    base = dict(origin="DEL", destination="BOM", departure_date=date(2026, 12, 20))
    base.update(kw)
    return FlightSearchRequest(**base)


def test_be01_filter_hash_differs_per_filter():
    hashes = {
        _req().filter_hash,
        _req(max_stops=0).filter_hash,
        _req(max_stops=1).filter_hash,
        _req(airlines=["6E"]).filter_hash,
        _req(airlines=["AI"]).filter_hash,
        _req(max_price=5000).filter_hash,
        _req(max_price=9000).filter_hash,
    }
    assert len(hashes) == 7


@pytest.mark.parametrize("p1,p2", [(123456.2, 123456.4), (1234567.1, 1234567.2), (99999.99, 100000.0), (0.1, 0.10000001)])
def test_be01_filter_hash_distinguishes_close_and_large_prices(p1, p2):
    # Regression: ':g' formatting kept 6 significant digits and collided these.
    assert _req(max_price=p1).filter_hash != _req(max_price=p2).filter_hash


def test_be01_filter_hash_equal_prices_share_key():
    assert _req(max_price=5000).filter_hash == _req(max_price=5000.0).filter_hash


def test_be01_filter_hash_is_order_and_case_insensitive_for_airlines():
    assert _req(airlines=["AI", "6e"]).filter_hash == _req(airlines=["6E", "ai"]).filter_hash


def test_be01_search_hash_unchanged_so_db_column_and_refresher_still_work():
    # search_hash is persisted in String(64) columns and used by the refresher's
    # `flight_search:{search_hash}:*` invalidation - it must ignore filters.
    plain = _req()
    filtered = _req(max_stops=0, airlines=["6E", "AI", "UK", "SG", "QP", "IX"], max_price=12345.5)
    assert plain.search_hash == filtered.search_hash
    assert len(filtered.search_hash) <= 64


@pytest.mark.asyncio
async def test_be01_filtered_search_not_served_from_unfiltered_cache(monkeypatch):
    """Cached unfiltered results must not be returned for a filtered query."""
    from flight_aggregator.cache.memory_cache import MemoryCache
    from flight_aggregator.services import flight_service as fs_mod

    cache = MemoryCache()

    async def _get_cache():
        return cache

    seen_keys = []
    orig_get = cache.get

    async def _spy_get(key):
        seen_keys.append(key)
        return await orig_get(key)

    monkeypatch.setattr(cache, "get", _spy_get)
    monkeypatch.setattr(fs_mod, "get_cache", _get_cache)

    # Plant an "unfiltered" response under the unfiltered key
    unfiltered = _req()
    planted_key = (
        f"flight_search:{unfiltered.search_hash}:{unfiltered.filter_hash}:"
        f"{unfiltered.sort_by.value}:{unfiltered.page}:{unfiltered.page_size}"
    )
    await cache.set(planted_key, {"poison": True})

    async def _no_db(*a, **k):
        raise RuntimeError("stop after cache lookup")

    monkeypatch.setattr(fs_mod.FlightService, "_query_database_flights", classmethod(lambda cls, s, r: _no_db()))

    with pytest.raises(RuntimeError, match="stop after cache lookup"):
        await fs_mod.FlightService.search(None, _req(max_stops=0))
    assert seen_keys and seen_keys[0] != planted_key
    # Refresher's invalidation pattern still matches the filtered key
    assert seen_keys[0].startswith(f"flight_search:{unfiltered.search_hash}:")


# --------------------------------------------------------------------------- #
# BE-02 - Redis must round-trip strings exactly
# --------------------------------------------------------------------------- #
class _FakeRedis:
    def __init__(self):
        self.store = {}

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, val):
        self.store[key] = val

    async def setex(self, key, ttl, val):
        self.store[key] = val


@pytest.mark.asyncio
@pytest.mark.parametrize("value", ["123", "true", "null", "[1,2]", '"quoted"', "plain", 123, {"a": "1"}, [1, "2"]])
async def test_be02_redis_round_trips_values_exactly(value):
    from flight_aggregator.cache.redis_cache import RedisCache

    rc = RedisCache("redis://unused")
    fake = _FakeRedis()

    async def _client():
        return fake

    rc._get_client = _client
    await rc.set("k", value, ttl_seconds=10)
    got = await rc.get("k")
    assert got == value and type(got) is type(value)


# --------------------------------------------------------------------------- #
# BE-03 - no redirect loops in CITY_SLUG_ALIASES; DB still matches both spellings
# --------------------------------------------------------------------------- #
def test_be03_city_slug_aliases_have_no_cycles_or_chains():
    from flight_aggregator.api.routers.hotels import CITY_SLUG_ALIASES

    for src, dst in CITY_SLUG_ALIASES.items():
        assert src != dst, f"self-alias {src}"
        # canonical targets must not themselves redirect (prevents loops and chains)
        assert dst not in CITY_SLUG_ALIASES, f"{src} -> {dst} -> {CITY_SLUG_ALIASES[dst]}"


def test_be03_db_candidates_include_both_bengaluru_spellings():
    from flight_aggregator.api.routers.hotels import CITY_SLUG_ALIASES, city_slug_db_candidates

    canonical = CITY_SLUG_ALIASES.get("bangalore", "bangalore")
    assert canonical == "bengaluru"
    assert city_slug_db_candidates("bengaluru") == ["bengaluru", "bangalore"]
    assert city_slug_db_candidates("delhi") == ["delhi"]


@pytest.mark.asyncio
async def test_be03_bangalore_redirects_once_and_bengaluru_does_not_redirect(client: AsyncClient):
    r1 = await client.get("/hotels/karnataka/bangalore", follow_redirects=False)
    assert r1.status_code == 301
    assert r1.headers["location"] == "/hotels/karnataka/bengaluru"

    r2 = await client.get("/hotels/karnataka/bengaluru", follow_redirects=False)
    assert r2.status_code == 200


# --------------------------------------------------------------------------- #
# BE-05 - /routes with both origin and destination must not crash (MySQL 1066)
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_be05_routes_with_origin_and_destination(client: AsyncClient, auth_headers: dict):
    res = await client.get("/routes?origin=DEL&destination=BOM", headers=auth_headers)
    assert res.status_code == 200, res.text
    body = res.json()
    for item in body["items"]:
        assert item["origin"] == "DEL" and item["destination"] == "BOM"


def test_be05_routes_sql_uses_distinct_airport_aliases():
    from sqlalchemy import select
    from sqlalchemy.dialects import mysql
    from sqlalchemy.orm import aliased
    from flight_aggregator.models.aviation import Airport, Route

    # Mirror of MetadataService.get_routes join construction
    o = aliased(Airport, name="orig_airport")
    d = aliased(Airport, name="dest_airport")
    stmt = (
        select(Route)
        .join(o, Route.origin_airport_id == o.id).where(o.iata_code == "DEL")
        .join(d, Route.destination_airport_id == d.id).where(d.iata_code == "BOM")
    )
    sql = str(stmt.compile(dialect=mysql.dialect()))
    assert "airports AS orig_airport" in sql and "airports AS dest_airport" in sql


# --------------------------------------------------------------------------- #
# BE-06b - AirLabs import script must not reference undefined `is_mysql`
# --------------------------------------------------------------------------- #
def test_be06b_airlabs_script_has_no_undefined_is_mysql():
    path = SRC / "scripts" / "import_airlabs_real_schedules.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert "is_mysql" not in names


# --------------------------------------------------------------------------- #
# BE-08b - admin upload rejects unknown import modes with HTTP 400
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["delete_all", "REPLACE ALL", "drop", "preview; DROP TABLE airlines"])
async def test_be08b_upload_rejects_invalid_mode(client: AsyncClient, monkeypatch, mode):
    from flight_aggregator.api.app import app
    from flight_aggregator.api.dependencies import require_admin_user
    from flight_aggregator.services.admin_service import AdminService

    # SAFETY: AdminService.import_records writes through the sync db_helper, which
    # targets the LIVE database (not the *_test schema). Trip-wire it so this test
    # can never import data even if mode validation regresses.
    def _must_not_import(*a, **k):
        raise AssertionError("import_records reached despite invalid mode")

    monkeypatch.setattr(AdminService, "import_records", staticmethod(_must_not_import))
    app.dependency_overrides[require_admin_user] = lambda: {"id": 999, "username": "test_admin", "role": "admin"}
    try:
        res = await client.post(
            "/api/v1/admin/upload/airlines",
            files={"file": ("a.csv", b"iata_code,name\nZZ,Test\n", "text/csv")},
            data={"mode": mode},
            headers={"Origin": "http://test"},
        )
        assert res.status_code == 400, res.text
        assert "Invalid import mode" in res.json()["detail"]
    finally:
        app.dependency_overrides.pop(require_admin_user, None)


def test_be08b_allowed_modes_constant():
    from flight_aggregator.api.routers.admin_manager import ALLOWED_IMPORT_MODES

    assert ALLOWED_IMPORT_MODES == {"preview", "append", "upsert", "replace"}


# --------------------------------------------------------------------------- #
# FE-02 - buses.html must render with None telemetry; busdetails link uses prefix
# --------------------------------------------------------------------------- #
def _render_snippet(path: Path, marker_start: str, marker_end: str, **ctx) -> str:
    text = path.read_text(encoding="utf-8")
    start = text.index(marker_start)
    end = text.index(marker_end, start)
    env = Environment()
    return env.from_string(text[start:end]).render(**ctx)


MARK = "{#- Operator data only"
NOT_PUBLISHED = ("Timings not published", "Frequency not published", "Fare unavailable")
INVENTED = ("₹5 to ₹25", "Every 8", "05:30", "11:00 PM", "Electric Ac Fleet", "Transit Terminal", "None")


def test_fe02_buses_info_grid_renders_with_none_telemetry():
    # Missing operator data must neither crash nor be replaced by invented values.
    tpl = SRC / "templates" / "dtc_bus" / "buses.html"
    none_telemetry = {
        "first_bus_time": None, "last_bus_time": None, "frequency_minutes": None,
        "bus_type": None, "fare_min": None, "fare_max": None, "depot_name": None,
    }
    html = _render_snippet(tpl, MARK, "<!-- Departure Slots -->", bus_data={"telemetry": none_telemetry})
    assert all(t in html for t in NOT_PUBLISHED), html
    assert not any(t in html for t in INVENTED)


@pytest.mark.parametrize("telemetry", [None, {}, "missing"])
def test_fe02_buses_info_grid_renders_without_any_telemetry(telemetry):
    tpl = SRC / "templates" / "dtc_bus" / "buses.html"
    bus_data = {} if telemetry == "missing" else {"telemetry": telemetry}
    html = _render_snippet(tpl, MARK, "<!-- Departure Slots -->", bus_data=bus_data)
    assert all(t in html for t in NOT_PUBLISHED) and not any(t in html for t in INVENTED)
    # helpline block (further down, same scope) must also render, without an invented depot
    full = _render_snippet(tpl, MARK, "passenger helpline.", bus_data=bus_data, operator_name="DTC")
    assert "Commuter Support" in full and "Depot:" not in full


def test_fe02_real_telemetry_is_shown():
    tpl = SRC / "templates" / "dtc_bus" / "buses.html"
    t = {"first_bus_time": "06:10", "last_bus_time": "22:40", "frequency_minutes": 12, "bus_type": "ELECTRIC_AC",
         "fare_min": 10.0, "fare_max": 25.0, "depot_name": "Rajghat Depot"}
    full = _render_snippet(tpl, MARK, "passenger helpline.", bus_data={"telemetry": t}, operator_name="DTC")
    for s in ("06:10 – 22:40", "About every 12 minutes", "Electric Ac Fleet", "₹10 to ₹25", "Depot: <strong>Rajghat Depot</strong>"):
        assert s in full, s
    assert "AM" not in full.split("Operational Service Hours")[1].split("</p>")[0]  # no "22:40 PM"


def test_fe02_zero_fare_is_shown_not_replaced_by_default():
    # Regression: default(5.0, true) treats 0 as missing and would show ₹5 for a free route.
    tpl = SRC / "templates" / "dtc_bus" / "buses.html"
    html = _render_snippet(
        tpl, MARK, "<!-- Departure Slots -->",
        bus_data={"telemetry": {"fare_min": 0.0, "fare_max": 0.0, "frequency_minutes": 10}},
    )
    assert "₹0 to ₹0" in html
    assert "About every 10 minutes" in html


def test_fe02_non_numeric_telemetry_is_not_published_instead_of_crashing():
    tpl = SRC / "templates" / "dtc_bus" / "buses.html"
    html = _render_snippet(
        tpl, MARK, "<!-- Departure Slots -->",
        bus_data={"telemetry": {"fare_min": "n/a", "fare_max": "", "frequency_minutes": "often"}},
    )
    assert "Frequency not published" in html and "Fare unavailable" in html
    assert not any(t in html for t in INVENTED)


def test_fe02_buses_templates_have_no_defaults_on_telemetry():
    import re

    text = (SRC / "templates" / "dtc_bus" / "buses.html").read_text(encoding="utf-8")
    # no default() on operator fields at all: missing values are shown as not published
    assert not re.findall(r"_t\.\w+\|default\(", text)
    # no direct `bus_data.telemetry.<field>` reads in the info/helpline area (crash if key missing)
    assert not re.search(r"bus_data\.telemetry\.(first_bus_time|last_bus_time|bus_type|depot_name|frequency_minutes|fare_min|fare_max)", text)



def test_fe02_busdetails_has_no_hardcoded_dtc_link():
    env = Environment(loader=FileSystemLoader(str(SRC / "templates")))
    src = env.loader.get_source(env, "dtc_bus/busdetails.html")[0]
    assert 'href="/dtc-bus-route/"' not in src


# --------------------------------------------------------------------------- #
# FE-03 - admin.js reads `pages` from the API response
# --------------------------------------------------------------------------- #
def test_fe03_admin_js_uses_pages_key():
    js = (ROOT / "frontend" / "js" / "admin.js").read_text(encoding="utf-8")
    assert "data.pages || data.total_pages || 1" in js
    assert "this.renderPagination(data.page, data.total_pages" not in js


def test_fe03_backend_still_returns_pages_key():
    src = (SRC / "services" / "admin_service.py").read_text(encoding="utf-8")
    assert '"pages": pages' in src


# --------------------------------------------------------------------------- #
# INF-01a - python-docx declared in both requirements files and importable
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("req", ["requirements.txt", "backend/requirements.txt"])
def test_inf01a_python_docx_in_requirements(req):
    lines = (ROOT / req).read_text(encoding="utf-8").lower().splitlines()
    assert any(l.strip().startswith("python-docx") for l in lines)


def test_inf01a_python_docx_importable():
    import docx  # noqa: F401

"""Admin grid: deep pages, searches and cached totals, compared with the queries they replaced."""

import math

import pytest
import pytest_asyncio

import flight_aggregator.cache as cache_mod
from flight_aggregator.cache.memory_cache import MemoryCache
from flight_aggregator.core.config import settings
from flight_aggregator.core.db_helper import MySQLCursorWrapper, get_db_connection
from flight_aggregator.core.security import escape_like_wildcards
from flight_aggregator.services.admin_service import TABLE_DEFINITIONS, AdminService

SPECIAL = ["%", "_", "'", '"', "\\", "!", "?", "%s", "' OR 1=1 -- ", "दिल्ली", "zzzzqq", "  "]


def rows(sql, params=None):
    with get_db_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _where(table, search):
    """The search condition as the old code built it."""
    if not search or not search.strip():
        return "", []
    columns = {r["Field"] for r in rows(f"DESCRIBE `{table}`")}
    fields = [f for f in TABLE_DEFINITIONS[table]["search_fields"] if f in columns]
    return "WHERE (" + " OR ".join(f"`{f}` LIKE ? ESCAPE '!'" for f in fields) + ")", [f"%{escape_like_wildcards(search)}%"] * len(fields)


def _old_page(table, page, limit, search=None, sort_by=None, order="ASC"):
    """The old query, plus the primary key as tie-breaker where the sort column is another one."""
    pk = TABLE_DEFINITIONS[table]["primary_key"]
    sort_by = sort_by or TABLE_DEFINITIONS[table]["default_sort"]
    where, params = _where(table, search)
    total = rows(f"SELECT COUNT(*) AS n FROM `{table}` {where}", params)[0]["n"]
    tie = "" if sort_by == pk else f", `{pk}` {order}"
    data = rows(f"SELECT * FROM `{table}` {where} ORDER BY `{sort_by}` {order}{tie} LIMIT ? OFFSET ?", params + [limit, (page - 1) * limit])
    return total, data


def _check(table, page, limit=25, search=None, sort_by=None, order="asc"):
    total, data = _old_page(table, page, limit, search, sort_by, order.upper())
    for known in (None, total):  # total counted inside, or handed over by the router
        new = AdminService.get_records(table, page, limit, search, sort_by, order, total=known)
        assert new["records"] == data, (table, page, search, sort_by, order)
        assert (new["total"], new["pages"], new["page"], new["limit"]) == (total, math.ceil(total / limit), page, limit)
    return total


@pytest.mark.parametrize("table", TABLE_DEFINITIONS)
def test_pages_of_every_table(table):
    total = _check(table, 1)
    last = max(1, math.ceil(total / 25))
    for page in {2, last // 2, last // 2 + 1, last // 2 + 2, last - 1, last, last + 1, last + 50}:
        if page >= 1:
            _check(table, page)
            _check(table, page, order="desc")


@pytest.mark.parametrize("table,column", [
    ("flights", "departure_time"), ("flights", "stops"), ("flights", "terminal_origin"), ("hotels", "rating"),
    ("hotels", "city"), ("rail_route", "trainno"), ("rail_stations", "train_count"), ("bus_route_info", "stop_seq"),
])
def test_sorting_by_other_columns(table, column):
    total = rows(f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]
    for page in (1, 3, total // 50, total // 25 - 1, math.ceil(total / 25)):
        for order in ("asc", "desc"):
            _check(table, max(1, page), sort_by=column, order=order)


@pytest.mark.parametrize("table,search", [
    ("flights", "6E-2"), ("flights", "T1"), ("hotels", "goa"), ("rail_time", "rajdhani"), ("rail_route", "NDLS"),
    *[(t, s) for t in ("flights", "bus_info") for s in SPECIAL],
])
def test_searches(table, search):
    total = _check(table, 1, search=search)
    last = math.ceil(total / 25)
    for page in {2, last, last + 1} - {0, 1}:
        _check(table, page, search=search, order="desc")


def test_paging_through_a_tied_column_shows_every_row_once():
    total = rows("SELECT COUNT(*) AS n FROM rail_time")[0]["n"]
    seen = []
    for page in range(1, math.ceil(total / 200) + 1):
        seen += [r["id"] for r in AdminService.get_records("rail_time", page, 200, sort_by="mon")["records"]]
    assert len(seen) == len(set(seen)) == total


def test_unknown_sort_column_and_table():
    assert AdminService.get_records("bus_info", sort_by="id; DROP TABLE x")["sort_by"] == "bus_no"
    for call in (AdminService.get_records, AdminService.count_records):
        with pytest.raises(ValueError, match="Unknown table key"):
            call("users")


# --------------------------------------------------------------------------- #
# Through the admin API: cached totals
# --------------------------------------------------------------------------- #
@pytest_asyncio.fixture
async def admin(client, monkeypatch):
    from flight_aggregator.api.app import app
    from flight_aggregator.api.dependencies import require_admin_user

    monkeypatch.setattr(cache_mod, "_cache_instance", MemoryCache())
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)
    app.dependency_overrides[require_admin_user] = lambda: {"id": 1, "username": "pytest", "role": "superadmin", "is_admin": True}
    yield client
    app.dependency_overrides.pop(require_admin_user, None)


@pytest.fixture
def counts(monkeypatch):
    seen = []
    original = MySQLCursorWrapper.execute

    def _record(self, query, params=None):
        if query.startswith("SELECT COUNT(*)"):
            seen.append(query)
        return original(self, query, params)

    monkeypatch.setattr(MySQLCursorWrapper, "execute", _record)
    return seen


async def _get(admin, table, **params):
    res = await admin.get(f"/api/v1/admin/data/{table}", params=params)
    assert res.status_code == 200, res.text
    return res.json()


async def test_next_page_of_a_search_does_not_count_again(admin, counts):
    first = await _get(admin, "hotels", search="goa")
    second = await _get(admin, "hotels", search=" goa ", page=2)
    assert len(counts) == 1 and first["total"] == second["total"] > 25
    assert not {r["id"] for r in first["records"]} & {r["id"] for r in second["records"]}
    await _get(admin, "hotels", search="agra")
    assert len(counts) == 2


async def test_total_follows_admin_edits_immediately(admin):
    row = {"bus_no": "PYT-4", "origin_stationname": "A", "destination_stationname": "B", "slug": "pyt-4", "city": "Delhi"}
    all_before = (await _get(admin, "bus_info"))["total"]
    assert (await _get(admin, "bus_info", search="PYT-4"))["total"] == 0
    created = (await admin.post("/api/v1/admin/data/bus_info", json=row)).json()["data"]
    try:
        assert (await _get(admin, "bus_info"))["total"] == all_before + 1
        found = await _get(admin, "bus_info", search="PYT-4")
        assert found["total"] == 1 and found["records"][0]["id"] == created["id"]
    finally:
        await admin.delete(f"/api/v1/admin/data/bus_info/{created['id']}")
    assert (await _get(admin, "bus_info"))["total"] == all_before
    assert (await _get(admin, "bus_info", search="PYT-4"))["records"] == []


async def test_rows_added_by_direct_sql_are_found_despite_an_earlier_empty_search(admin):
    assert (await _get(admin, "bus_info", search="PYT-5"))["total"] == 0
    with get_db_connection() as conn:
        conn.execute("INSERT INTO bus_info (bus_no, origin_stationname, destination_stationname, slug) VALUES ('PYT-5','A','B','pyt-5')")
    try:
        assert (await _get(admin, "bus_info", search="PYT-5"))["total"] == 1
    finally:
        with get_db_connection() as conn:
            conn.execute("DELETE FROM bus_info WHERE bus_no = 'PYT-5'")


async def test_last_page_is_right_even_when_the_cached_total_is_old(admin):
    total = (await _get(admin, "bus_info", sort_by="id"))["total"]
    with get_db_connection() as conn:
        conn.execute("INSERT INTO bus_info (bus_no, origin_stationname, destination_stationname, slug) VALUES ('PYT-6','A','B','pyt-6')")
    try:
        last = await _get(admin, "bus_info", sort_by="id", page=math.ceil((total + 1) / 25))
        assert last["total"] == total + 1 and last["records"][-1]["bus_no"] == "PYT-6"
    finally:
        with get_db_connection() as conn:
            conn.execute("DELETE FROM bus_info WHERE bus_no = 'PYT-6'")


async def test_unknown_table_still_answers_404(admin):
    assert (await admin.get("/api/v1/admin/data/users")).status_code == 404

"""bus_info, bus_route_info and rail_time: the auto-increment migration and adding rows in the admin panel."""

import os
import subprocess
import sys
from pathlib import Path

import pymysql
import pytest
import pytest_asyncio

import flight_aggregator.cache as cache_mod
from flight_aggregator.cache.memory_cache import MemoryCache
from flight_aggregator.core.config import settings
from flight_aggregator.core.db_helper import get_db_connection

ROOT = Path(__file__).resolve().parents[2]
TABLES = ("bus_info", "bus_route_info", "rail_time")
BEFORE, HEAD = "a7b3c9d1e402", "c5d8e2f0b713"

NEW_ROWS = {
    "bus_info": {"bus_no": "PYT-1", "origin_stationname": "A & B", "destination_stationname": "C", "slug": "pyt-1", "city": "Delhi"},
    "bus_route_info": {"bus_no": "PYT-1", "origin_stationname": "A", "destination_stationname": "C", "station_between": "PYT Stop", "stop_seq": 1, "city": "Delhi"},
    "rail_time": {"trainno": "99991", "trainname": "PYT EXP", "origin_stationname": "A", "destination_stationname": "C", "slug": "99991-pyt"},
}
EDITS = {
    "bus_info": {"destination_stationname": "दिल्ली"},
    "bus_route_info": {"station_between": "PYT Stop's \"new\" name"},
    "rail_time": {"trainname": "PYT MAIL"},
}


# --------------------------------------------------------------------------- #
# The migration, on a scratch copy of the three tables
# --------------------------------------------------------------------------- #
class Scratch:
    def __init__(self, conn):
        self.conn, self.db = conn, f"{settings.MYSQL_DATABASE}_ids"

    def sql(self, query):
        with self.conn.cursor() as cur:
            cur.execute(query)
            return cur.fetchall()

    def alembic(self, *args):
        url = settings.DATABASE_URL.rsplit("/", 1)[0] + "/" + self.db
        env = dict(os.environ, MYSQL_DATABASE=self.db, DATABASE_URL=url, APP_ENV="development",
                   PYTHONPATH=str(ROOT / "backend" / "src"))
        p = subprocess.run([sys.executable, "-m", "alembic", "-c", "alembic.ini", *args], cwd=ROOT / "database",
                           env=env, capture_output=True, text=True, timeout=180)
        return p.returncode, p.stdout + p.stderr

    def rows(self):
        return {t: self.sql(f"SELECT * FROM `{self.db}`.{t} ORDER BY id") for t in TABLES}

    def is_auto(self, table):
        return "AUTO_INCREMENT" in self.sql(f"SHOW CREATE TABLE `{self.db}`.{table}")[0][1].split("PRIMARY KEY")[0]


@pytest.fixture
def scratch(init_test_database):
    assert settings.MYSQL_DATABASE.endswith("_test")
    # connect via the test schema (the isolation tripwire rejects schema-less connections)
    conn = pymysql.connect(host=settings.MYSQL_HOST, port=int(settings.MYSQL_PORT), user=settings.MYSQL_USER,
                           password=settings.MYSQL_PASSWORD, database=settings.MYSQL_DATABASE, autocommit=True)
    s = Scratch(conn)
    s.sql(f"DROP DATABASE IF EXISTS `{s.db}`")
    s.sql(f"CREATE DATABASE `{s.db}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    for t in TABLES:
        s.sql(f"CREATE TABLE `{s.db}`.{t} LIKE {t}")
        s.sql(f"INSERT INTO `{s.db}`.{t} SELECT * FROM {t}")
        s.sql(f"ALTER TABLE `{s.db}`.{t} MODIFY COLUMN id INT NOT NULL")  # as in the original database
    code, out = s.alembic("upgrade", BEFORE)
    assert code == 0, out[-1500:]
    yield s
    s.sql(f"DROP DATABASE IF EXISTS `{s.db}`")
    conn.close()


def test_migration_keeps_rows_and_numbers_after_the_highest_id(scratch):
    before = scratch.rows()
    assert all(before.values()) and not any(scratch.is_auto(t) for t in TABLES)

    for _ in range(2):  # the second run has nothing to do
        code, out = scratch.alembic("upgrade", "head")
        assert code == 0, out[-1500:]
    assert scratch.rows() == before and all(scratch.is_auto(t) for t in TABLES)

    highest = before["bus_info"][-1][0]
    with scratch.conn.cursor() as cur:
        cur.execute(f"INSERT INTO `{scratch.db}`.bus_info (bus_no, origin_stationname, destination_stationname, slug) VALUES ('T','T','T','T')")
        assert cur.lastrowid > highest
        cur.execute(f"DELETE FROM `{scratch.db}`.bus_info WHERE id = %s", (cur.lastrowid,))

    code, out = scratch.alembic("downgrade", BEFORE)
    assert code == 0, out[-1500:]
    assert scratch.rows() == before and not any(scratch.is_auto(t) for t in TABLES)


def test_migration_changes_nothing_when_an_id_would_be_renumbered(scratch):
    scratch.sql(f"UPDATE `{scratch.db}`.rail_time SET id = 0 ORDER BY id LIMIT 1")
    code, out = scratch.alembic("upgrade", "head")
    assert code != 0 and "ids of 0 or below" in out
    assert not any(scratch.is_auto(t) for t in TABLES)  # also not the tables that come first


def test_migration_gives_up_instead_of_blocking_the_table(scratch):
    source = (ROOT / "database" / "alembic" / "versions" / f"{HEAD}_reference_id_auto_increment.py").read_text(encoding="utf-8")
    assert "LOCK_WAIT_SECONDS = 30" in source
    scratch.conn.autocommit(False)
    scratch.sql(f"SELECT COUNT(*) FROM `{scratch.db}`.bus_info")  # an open transaction holds the table
    code, out = scratch.alembic("upgrade", "head")
    scratch.conn.rollback()
    scratch.conn.autocommit(True)
    assert code != 0 and "Lock wait timeout exceeded" in out
    assert scratch.alembic("upgrade", "head")[0] == 0  # works once the table is free


def test_migration_skips_tables_that_were_never_imported(scratch):
    scratch.sql(f"DROP TABLE `{scratch.db}`.bus_info")
    code, out = scratch.alembic("upgrade", "head")
    assert code == 0, out[-1500:]
    assert scratch.is_auto("rail_time") and scratch.is_auto("bus_route_info")


# --------------------------------------------------------------------------- #
# Admin panel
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


def _max_id(table):
    with get_db_connection() as conn:
        return conn.execute(f"SELECT MAX(id) FROM {table}").fetchone()[0]


def _all_rows(table):
    with get_db_connection() as conn:
        return conn.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()


@pytest.mark.parametrize("table", TABLES)
async def test_create_update_delete_without_giving_an_id(admin, table):
    existing, highest = _all_rows(table), _max_id(table)
    url = f"/api/v1/admin/data/{table}"

    created = await admin.post(url, json=NEW_ROWS[table])
    assert created.status_code == 200, created.text
    new_id = created.json()["data"]["id"]
    try:
        assert new_id > highest
        saved = (await admin.get(f"{url}/{new_id}")).json()["data"]
        assert {k: saved[k] for k in NEW_ROWS[table]} == NEW_ROWS[table]

        again = await admin.post(url, json=NEW_ROWS[table])
        assert again.status_code == 409  # duplicate check still applies

        updated = await admin.put(f"{url}/{new_id}", json=EDITS[table])
        assert updated.status_code == 200, updated.text
        assert (await admin.get(f"{url}/{new_id}")).json()["data"] == {**saved, **EDITS[table]}
    finally:
        assert (await admin.delete(f"{url}/{new_id}")).status_code == 200
    assert (await admin.get(f"{url}/{new_id}")).status_code == 404
    assert _all_rows(table) == existing


@pytest.mark.parametrize("table", TABLES)
async def test_upload_without_an_id_column(admin, table):
    existing, highest = _all_rows(table), _max_id(table)
    row = {k: str(v).replace("&", "and") for k, v in NEW_ROWS[table].items()}
    csv = (",".join(row) + "\n" + ",".join(row.values()) + "\n").encode()
    res = await admin.post(f"/api/v1/admin/upload/{table}", data={"mode": "append"}, files={"file": ("r.csv", csv, "text/csv")})
    assert res.status_code == 200 and res.json()["inserted"] == 1, res.text
    new_id = _max_id(table)
    assert new_id > highest
    res = await admin.post(f"/api/v1/admin/data/{table}/bulk-delete", json={"ids": [new_id]})
    assert res.status_code == 200
    assert _all_rows(table) == existing


async def test_new_bus_route_and_stop_appear_on_the_public_page(admin):
    ids = {}
    try:
        for table in ("bus_info", "bus_route_info"):
            ids[table] = (await admin.post(f"/api/v1/admin/data/{table}", json=NEW_ROWS[table])).json()["data"]["id"]
        page = await admin.get("/dtc-bus-route/route-for-pyt-1.html")
        assert page.status_code == 200 and "PYT Stop" in page.text
    finally:
        for table, row_id in ids.items():
            await admin.delete(f"/api/v1/admin/data/{table}/{row_id}")

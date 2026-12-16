"""The migration that records the indexes of the imported hotel, bus and railway tables."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pymysql
import pytest

from flight_aggregator.core.config import settings

ROOT = Path(__file__).resolve().parents[2]
BEFORE_REFERENCE, PREVIOUS, HEAD = "a7b3c9d1e402", "c5d8e2f0b713", "e1f4a6b9c827"

_spec = importlib.util.spec_from_file_location(
    "_index_migration", ROOT / "database" / "alembic" / "versions" / f"{HEAD}_reference_table_indexes.py"
)
migration = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(migration)
TABLES = tuple(migration.INDEXES)


class Scratch:
    def __init__(self, conn):
        self.conn, self.db = conn, f"{settings.MYSQL_DATABASE}_idx"

    def sql(self, query):
        with self.conn.cursor() as cur:
            cur.execute(query)
            return cur.fetchall()

    def alembic(self, *args):
        url = settings.DATABASE_URL.rsplit("/", 1)[0] + "/" + self.db
        env = dict(os.environ, MYSQL_DATABASE=self.db, DATABASE_URL=url, APP_ENV="development")
        env.pop("PYTHONPATH", None)
        p = subprocess.run([sys.executable, "-m", "alembic", "-c", "database/alembic.ini", *args], cwd=ROOT,  # as in README.md
                           env=env, capture_output=True, text=True, timeout=180)
        return p.returncode, p.stdout + p.stderr

    def upgrade(self):
        code, out = self.alembic("upgrade", "head")
        assert code == 0, out[-1500:]

    def indexes(self, db=None):
        found = {}
        for table, name, non_unique, column in self.sql(
            "SELECT TABLE_NAME, INDEX_NAME, NON_UNIQUE, COLUMN_NAME FROM information_schema.STATISTICS "
            f"WHERE TABLE_SCHEMA = '{db or self.db}' AND INDEX_NAME <> 'PRIMARY' ORDER BY TABLE_NAME, INDEX_NAME, SEQ_IN_INDEX"
        ):
            if table in TABLES:
                found.setdefault((table, name, not non_unique), []).append(column)
        return found

    def import_tables(self, with_indexes):
        for t in TABLES:
            self.sql(f"CREATE TABLE `{self.db}`.{t} LIKE {t}")
            if not with_indexes:
                for table, name, _ in self.indexes():
                    if table == t:
                        self.sql(f"ALTER TABLE `{self.db}`.{t} DROP INDEX `{name}`")
            self.sql(f"INSERT INTO `{self.db}`.{t} SELECT * FROM {t}")

    def rows(self):
        return {t: self.sql(f"SELECT * FROM `{self.db}`.{t} ORDER BY 1") for t in TABLES}


@pytest.fixture
def scratch(init_test_database):
    assert settings.MYSQL_DATABASE.endswith("_test")
    # connect via the test schema (the isolation tripwire rejects schema-less connections)
    conn = pymysql.connect(host=settings.MYSQL_HOST, port=int(settings.MYSQL_PORT), user=settings.MYSQL_USER,
                           password=settings.MYSQL_PASSWORD, database=settings.MYSQL_DATABASE, autocommit=True)
    s = Scratch(conn)
    s.sql(f"DROP DATABASE IF EXISTS `{s.db}`")
    s.sql(f"CREATE DATABASE `{s.db}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    yield s
    s.sql(f"DROP DATABASE IF EXISTS `{s.db}`")
    conn.close()


def _recorded():
    return {(t, name, (t, name) in migration.UNIQUE): list(cols) for t, defs in migration.INDEXES.items() for name, cols in defs.items()}


def test_recorded_indexes_are_those_of_the_real_tables(scratch):
    """The test schema mirrors the real tables. If this fails, an index was added or dropped by hand."""
    assert scratch.indexes(settings.MYSQL_DATABASE) == _recorded()


def test_existing_database_is_not_changed(scratch):
    scratch.import_tables(with_indexes=True)
    assert scratch.alembic("upgrade", PREVIOUS)[0] == 0
    ddl = {t: scratch.sql(f"SHOW CREATE TABLE `{scratch.db}`.{t}") for t in TABLES}
    scratch.upgrade()
    assert {t: scratch.sql(f"SHOW CREATE TABLE `{scratch.db}`.{t}") for t in TABLES} == ddl
    assert scratch.alembic("downgrade", PREVIOUS)[0] == 0
    assert scratch.indexes() == _recorded()  # downgrading keeps them


def test_new_database_gets_ids_and_indexes_after_the_import(scratch):
    scratch.upgrade()  # no reference tables yet
    scratch.import_tables(with_indexes=False)
    scratch.sql(f"ALTER TABLE `{scratch.db}`.rail_time MODIFY COLUMN id INT NOT NULL")
    before = scratch.rows()
    assert not scratch.indexes()

    assert scratch.alembic("stamp", BEFORE_REFERENCE)[0] == 0  # the steps in README.md
    scratch.upgrade()
    assert scratch.indexes() == _recorded() and scratch.rows() == before
    assert "AUTO_INCREMENT" in scratch.sql(f"SHOW CREATE TABLE `{scratch.db}`.rail_time")[0][1]


def test_wider_index_counts_but_a_partial_one_does_not(scratch):
    scratch.import_tables(with_indexes=False)
    scratch.sql(f"CREATE INDEX wide ON `{scratch.db}`.bus_info (city, bus_no)")
    scratch.sql(f"CREATE INDEX first_letters ON `{scratch.db}`.bus_info (slug(5))")
    scratch.upgrade()
    names = {name for table, name, _ in scratch.indexes() if table == "bus_info"}
    assert names == {"wide", "first_letters", "idx_bus_no", "idx_slug"}


@pytest.mark.parametrize("prepare,message", [
    ("CREATE INDEX idx_slug ON `{db}`.rail_time (trainname)", "idx_slug exists on"),
    ("UPDATE `{db}`.hotels SET uuid = 'same' ORDER BY id LIMIT 2", "duplicate values"),
])
def test_conflicts_stop_before_anything_is_changed(scratch, prepare, message):
    scratch.import_tables(with_indexes=False)
    scratch.sql(prepare.format(db=scratch.db))
    before = scratch.indexes()
    code, out = scratch.alembic("upgrade", "head")
    assert code != 0 and message in out
    assert scratch.indexes() == before

"""record the indexes of the imported reference tables

Revision ID: e1f4a6b9c827
Revises: c5d8e2f0b713
Create Date: 2026-12-16 13:00:00.000000

hotels, bus_* and rail_* are imported, not created by migrations, so the indexes their pages rely on
were recorded nowhere. This adds the ones that are missing. A database that already has them, such as
the one they were read from, is not changed.

An index counts as present if one with the same leading columns exists, whatever its name. Rows and
columns are never touched, and reads and writes continue while an index is built.

A new database has no reference tables yet when the migrations first run. After importing them (see README.md):
    alembic stamp a7b3c9d1e402
    alembic upgrade head
"""
from typing import Dict, List, Sequence, Tuple, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e1f4a6b9c827"
down_revision: Union[str, None] = "c5d8e2f0b713"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Give up instead of blocking the table's readers behind a long-running transaction
LOCK_WAIT_SECONDS = 30

INDEXES: Dict[str, Dict[str, Tuple[str, ...]]] = {
    "hotels": {
        "uuid": ("uuid",),
        "idx_hotels_city": ("city",),
        "idx_hotels_state": ("state",),
        "idx_hotels_category": ("category",),
        "idx_state_city": ("stateslug", "cityslug"),
        "idx_hotels_slug": ("slug",),
        "idx_hotels_city_slug": ("cityslug", "slug"),
    },
    "bus_info": {
        "idx_bus_no": ("bus_no",),
        "idx_slug": ("slug",),
        "idx_city": ("city",),
    },
    "bus_route_info": {
        "idx_bus_no": ("bus_no",),
        "idx_station_between": ("station_between",),
        "idx_city": ("city",),
    },
    "rail_route": {
        "idx_trainno": ("trainno",),
        "idx_stationcode": ("stationcode",),
        "idx_station_slug": ("station_slug",),
    },
    "rail_stations": {
        "idx_station_slug": ("station_slug",),
        "idx_stationname": ("stationname",),
    },
    "rail_time": {
        "idx_trainno": ("trainno",),
        "idx_origin_slug": ("origin_slug",),
        "idx_dest_slug": ("dest_slug",),
        "idx_slug": ("slug",),
    },
}
UNIQUE = {("hotels", "uuid")}


def _existing(table: str) -> Dict[str, dict]:
    """Index name -> its columns in order and whether it is unique."""
    found: Dict[str, dict] = {}
    for name, non_unique, column, part in op.get_bind().execute(
        sa.text(
            "SELECT INDEX_NAME, NON_UNIQUE, COLUMN_NAME, SUB_PART FROM information_schema.STATISTICS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t AND INDEX_TYPE = 'BTREE' ORDER BY INDEX_NAME, SEQ_IN_INDEX"
        ),
        {"t": table},
    ):
        entry = found.setdefault(name, {"columns": [], "unique": not non_unique})
        # An index on only the first characters of a column is not the same index
        entry["columns"].append(column if part is None else f"{column}({part})")
    return found


def _missing(table: str) -> List[str]:
    """ALTER TABLE clauses for the indexes this table lacks."""
    existing, clauses = _existing(table), []
    for name, columns in INDEXES[table].items():
        unique = (table, name) in UNIQUE
        if any(
            (tuple(e["columns"]) == columns and e["unique"]) if unique else tuple(e["columns"][: len(columns)]) == columns
            for e in existing.values()
        ):
            continue
        if name in existing:
            raise RuntimeError(
                f"{table}: index {name} exists on {existing[name]['columns']}, expected {list(columns)}. Nothing was changed."
            )
        if unique and op.get_bind().execute(
            sa.text(f"SELECT 1 FROM `{table}` GROUP BY {columns[0]} HAVING {columns[0]} IS NOT NULL AND COUNT(*) > 1 LIMIT 1")
        ).first():
            raise RuntimeError(f"{table}: {columns[0]} has duplicate values, so it cannot be unique. Nothing was changed.")
        cols = ", ".join(f"`{c}`" for c in columns)
        clauses.append(f"ADD {'UNIQUE ' if unique else ''}INDEX `{name}` ({cols})")
    return clauses


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    # MySQL cannot roll back ALTER TABLE, so every table is checked before the first one is changed
    pending = {table: _missing(table) for table in INDEXES if table in tables}
    op.execute(sa.text(f"SET SESSION lock_wait_timeout = {LOCK_WAIT_SECONDS}"))
    for table, clauses in pending.items():
        if clauses:
            op.execute(sa.text(f"ALTER TABLE `{table}` {', '.join(clauses)}, ALGORITHM=INPLACE, LOCK=NONE"))


def downgrade() -> None:
    """Keeps the indexes: they may have been there before this migration, and the pages need them."""

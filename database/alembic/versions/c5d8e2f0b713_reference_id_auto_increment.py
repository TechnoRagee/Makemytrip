"""auto-increment ids for bus_info, bus_route_info and rail_time

Revision ID: c5d8e2f0b713
Revises: a7b3c9d1e402
Create Date: 2026-12-16 10:00:00.000000

These imported tables have an integer primary key without AUTO_INCREMENT, so adding a row in the
admin panel failed with "Field 'id' doesn't have a default value".

Only the id column's AUTO_INCREMENT attribute changes. Rows, ids, other columns and indexes stay as
they are, and MySQL starts numbering after the highest existing id. MySQL rebuilds each table while
doing this; reads continue and writes to that table wait until it is done.

The tables are imported, not created by migrations: one that is absent or already has
AUTO_INCREMENT is skipped, so this can be run again safely.
"""
from typing import Optional, Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c5d8e2f0b713"
down_revision: Union[str, None] = "a7b3c9d1e402"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# A waiting ALTER TABLE also blocks every new query on that table, so give up soon (MySQL's default is
# one year). If it happens, nothing is lost: find the long-running transaction and run this again.
LOCK_WAIT_SECONDS = 30

TABLES = ("bus_info", "bus_route_info", "rail_time")


def _id_column(table: str) -> Optional[sa.Row]:
    return op.get_bind().execute(
        sa.text(
            "SELECT COLUMN_TYPE AS type, EXTRA AS extra FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t AND COLUMN_NAME = 'id'"
        ),
        {"t": table},
    ).first()


def _set_id_definition(table: str, definition: str) -> None:
    op.execute(sa.text(f"SET SESSION lock_wait_timeout = {LOCK_WAIT_SECONDS}"))
    op.execute(sa.text(f"ALTER TABLE `{table}` MODIFY COLUMN id {definition}"))


def _check_safe(table: str) -> None:
    bind = op.get_bind()
    pk = sa.inspect(bind).get_pk_constraint(table)["constrained_columns"]
    if pk != ["id"]:
        raise RuntimeError(f"{table}: expected primary key (id), found {pk}. Nothing was changed.")
    # MySQL would give a row with id 0 a new id
    if bind.execute(sa.text(f"SELECT COUNT(*) FROM `{table}` WHERE id <= 0")).scalar():
        raise RuntimeError(f"{table}: has ids of 0 or below. Nothing was changed.")


def upgrade() -> None:
    pending = []
    for table in TABLES:
        column = _id_column(table)
        if column is not None and "auto_increment" not in column.extra.lower():
            _check_safe(table)
            pending.append((table, column.type))
    # MySQL cannot roll back ALTER TABLE, so every table is checked before the first one is changed
    for table, column_type in pending:
        _set_id_definition(table, f"{column_type} NOT NULL AUTO_INCREMENT")


def downgrade() -> None:
    for table in TABLES:
        column = _id_column(table)
        if column is not None and "auto_increment" in column.extra.lower():
            _set_id_definition(table, f"{column.type} NOT NULL")

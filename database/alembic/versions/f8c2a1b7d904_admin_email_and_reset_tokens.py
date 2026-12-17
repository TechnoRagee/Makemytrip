"""add admin email column and hashed password reset tokens table

Revision ID: f8c2a1b7d904
Revises: e1f4a6b9c827
Create Date: 2026-12-17 11:20:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision: str = "f8c2a1b7d904"
down_revision: Union[str, None] = "e1f4a6b9c827"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table("admin_users"):
        cols = {c["name"] for c in inspector.get_columns("admin_users")}
        if "email" not in cols:
            op.add_column("admin_users", sa.Column("email", sa.String(254), nullable=True))
            op.create_unique_constraint("uq_admin_users_email", "admin_users", ["email"])

    if not inspector.has_table("admin_password_reset_tokens"):
        op.create_table(
            "admin_password_reset_tokens",
            sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column("admin_user_id", sa.Integer(), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False),
            sa.Column("expires_at", mysql.DATETIME(fsp=6), nullable=False),
            sa.Column("used_at", mysql.DATETIME(fsp=6), nullable=True),
            sa.Column("requested_ip", sa.String(64), nullable=True),
            sa.Column("created_at", mysql.DATETIME(fsp=6), server_default=sa.text("CURRENT_TIMESTAMP(6)"), nullable=False),
            sa.ForeignKeyConstraint(["admin_user_id"], ["admin_users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("token_hash"),
        )
        op.create_index("idx_reset_user_used", "admin_password_reset_tokens", ["admin_user_id", "used_at"])
        op.create_index("idx_reset_expires", "admin_password_reset_tokens", ["expires_at"])


def downgrade() -> None:
    pass

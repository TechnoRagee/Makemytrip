"""admin_users and audit_logs schema governance

Revision ID: a7b3c9d1e402
Revises: f4adf392d46f
Create Date: 2026-12-09 11:20:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "a7b3c9d1e402"
down_revision: Union[str, None] = "f4adf392d46f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("admin_users"):
        op.create_table(
            "admin_users",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("username", sa.String(100), nullable=False),
            sa.Column("display_name", sa.String(150), nullable=True),
            sa.Column("password_hash", sa.String(255), nullable=False),
            sa.Column("role", sa.String(50), nullable=False, server_default="admin"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("token_version", sa.Integer(), nullable=False, server_default=sa.text("1")),
            sa.Column("last_login", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
            sa.Column("updated_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("username"),
        )

    if not inspector.has_table("audit_logs"):
        op.create_table(
            "audit_logs",
            sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column("event_id", sa.String(36), nullable=False),
            sa.Column("timestamp", sa.DateTime(), nullable=False),
            sa.Column("actor_id", sa.String(100), nullable=False, server_default="SYSTEM"),
            sa.Column("actor_username", sa.String(100), nullable=True),
            sa.Column("actor_role", sa.String(50), nullable=False, server_default="SYSTEM"),
            sa.Column("action", sa.String(64), nullable=False),
            sa.Column("module", sa.String(64), nullable=False),
            sa.Column("resource_type", sa.String(64), nullable=False, server_default=""),
            sa.Column("resource_id", sa.String(128), nullable=False, server_default=""),
            sa.Column("event_category", sa.String(48), nullable=False),
            sa.Column("severity", sa.String(16), nullable=False, server_default="LOW"),
            sa.Column("outcome", sa.String(16), nullable=False, server_default="SUCCESS"),
            sa.Column("source_ip", sa.String(64), nullable=False, server_default="unknown"),
            sa.Column("user_agent", sa.String(300), nullable=False, server_default=""),
            sa.Column("request_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("metadata", sa.Text(), nullable=True),
            sa.Column("before_values", sa.Text(), nullable=True),
            sa.Column("after_values", sa.Text(), nullable=True),
            sa.Column("failure_reason", sa.String(500), nullable=True),
            sa.Column("prev_hash", sa.String(64), nullable=False),
            sa.Column("record_hash", sa.String(64), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("event_id"),
        )
        op.create_index("idx_audit_ts", "audit_logs", ["timestamp"])
        op.create_index("idx_audit_actor", "audit_logs", ["actor_username"])
        op.create_index("idx_audit_category", "audit_logs", ["event_category"])
        op.create_index("idx_audit_severity", "audit_logs", ["severity"])
        op.create_index("idx_audit_outcome", "audit_logs", ["outcome"])
        op.create_index("idx_audit_module", "audit_logs", ["module"])
        op.create_index("idx_audit_action", "audit_logs", ["action"])
        op.create_index("idx_audit_request_id", "audit_logs", ["request_id"])


def downgrade() -> None:
    pass

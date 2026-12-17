"""
SQLAlchemy ORM definitions for Admin Authentication & Immutable Audit Logs.
Aligns runtime schemas with Alembic metadata tracking.
"""

from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.mysql import DATETIME as MySQLDateTime
from sqlalchemy.orm import Mapped, mapped_column
from flight_aggregator.core.database import Base


class AdminUser(Base):
    __tablename__ = "admin_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    email: Mapped[Optional[str]] = mapped_column(String(254), unique=True, nullable=True)
    display_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(50), nullable=False, default="admin")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_login: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=text("CURRENT_TIMESTAMP"),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=text("CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
        nullable=False,
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(MySQLDateTime(fsp=6), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(100), nullable=False, default="SYSTEM")
    actor_username: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    actor_role: Mapped[str] = mapped_column(String(50), nullable=False, default="SYSTEM")
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    module: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    resource_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    event_category: Mapped[str] = mapped_column(String(48), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="LOW")
    outcome: Mapped[str] = mapped_column(String(16), nullable=False, default="SUCCESS")
    source_ip: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    user_agent: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    metadata_json: Mapped[Optional[str]] = mapped_column("metadata", Text, nullable=True)
    before_values: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    after_values: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    failure_reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    record_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        Index("idx_audit_ts", "timestamp"),
        Index("idx_audit_actor", "actor_username"),
        Index("idx_audit_category", "event_category"),
        Index("idx_audit_severity", "severity"),
        Index("idx_audit_outcome", "outcome"),
        Index("idx_audit_module", "module"),
        Index("idx_audit_action", "action"),
        Index("idx_audit_request_id", "request_id"),
    )


class AdminPasswordResetToken(Base):
    __tablename__ = "admin_password_reset_tokens"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    admin_user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("admin_users.id", ondelete="CASCADE"),
        nullable=False,
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(MySQLDateTime(fsp=6), nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(MySQLDateTime(fsp=6), nullable=True)
    requested_ip: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        MySQLDateTime(fsp=6),
        server_default=text("CURRENT_TIMESTAMP(6)"),
        nullable=False,
    )

    __table_args__ = (
        Index("idx_reset_user_used", "admin_user_id", "used_at"),
        Index("idx_reset_expires", "expires_at"),
    )

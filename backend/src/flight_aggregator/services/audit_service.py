"""
Centralized Enterprise Audit Logging, Tamper-Evident Hash Chaining,
Secret Redaction, Log Rotation, and Security Anomaly Monitoring Service.
"""

from __future__ import annotations

import contextvars
import gzip
import hashlib
import json
import logging
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from flight_aggregator.core.db_helper import get_db_connection
from flight_aggregator.core.logging import logger as app_logger, request_context_var, _sanitize_for_log
from flight_aggregator.core.security import escape_like_wildcards

# Alias shared request context variable across logging and audit services
_req_ctx_var = request_context_var

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
LOG_DIR = WORKSPACE_ROOT / "logs"
AUDIT_LOG_FILE = LOG_DIR / "audit.log"

_SENSITIVE_KEY_PATTERN = re.compile(
    r"(password|passwd|pwd|secret|token|api[_-]?key|authorization|cookie|credential|private[_-]?key|salt|hash)",
    re.IGNORECASE,
)

# Dedicated rotating structured JSON-lines file logger for audit resilience
_file_lock = threading.Lock()
_audit_file_logger: Optional[logging.Logger] = None


def _get_audit_file_logger() -> logging.Logger:
    global _audit_file_logger
    if _audit_file_logger is not None:
        return _audit_file_logger
    with _file_lock:
        if _audit_file_logger is not None:
            return _audit_file_logger
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        lg = logging.getLogger("flight_aggregator.audit_stream")
        lg.setLevel(logging.INFO)
        lg.propagate = False
        if not lg.handlers:
            handler = RotatingFileHandler(
                filename=str(AUDIT_LOG_FILE),
                maxBytes=10 * 1024 * 1024,  # 10 MB per file
                backupCount=10,
                encoding="utf-8",
            )
            handler.setFormatter(logging.Formatter("%(message)s"))
            lg.addHandler(handler)
        _audit_file_logger = lg
        return _audit_file_logger


def set_request_context(request_id: str, source_ip: str, user_agent: str) -> contextvars.Token:
    """Attach correlation ID, resolved client IP, and User-Agent to current async context."""
    return _req_ctx_var.set(
        {
            "request_id": sanitize_log_value(request_id, max_len=64),
            "source_ip": sanitize_log_value(source_ip, max_len=64) or "unknown",
            "user_agent": sanitize_log_value(user_agent, max_len=280),
        }
    )


def reset_request_context(token: contextvars.Token) -> None:
    _req_ctx_var.reset(token)


def get_request_context() -> Dict[str, str]:
    return dict(_req_ctx_var.get())


def sanitize_log_value(val: Any, max_len: int = 500) -> str:
    """Neutralize control chars/newlines (CRLF log injection) and bound length."""
    if val is None:
        return ""
    text = str(val)
    text = re.sub(r"[\r\n\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    text = text.strip()
    if len(text) > max_len:
        return text[:max_len] + "..."
    return text


def redact_sensitive(data: Any, depth: int = 0) -> Any:
    """Recursively mask sensitive credentials/tokens/secrets before writing audit logs."""
    if depth > 6 or data is None:
        return data
    if isinstance(data, dict):
        sanitized: Dict[str, Any] = {}
        for k, v in data.items():
            key_str = sanitize_log_value(k, max_len=100)
            if _SENSITIVE_KEY_PATTERN.search(key_str):
                sanitized[key_str] = "[REDACTED]"
            else:
                sanitized[key_str] = redact_sensitive(v, depth + 1)
        return sanitized
    if isinstance(data, (list, tuple)):
        return [redact_sensitive(item, depth + 1) for item in data[:100]]
    if isinstance(data, (int, float, bool)):
        return data
    return sanitize_log_value(data, max_len=1000)


def _compute_record_hash(prev_hash: str, payload: Dict[str, Any]) -> str:
    canonical = json.dumps(
        {
            "prev_hash": prev_hash,
            "event_id": payload["event_id"],
            "timestamp": payload["timestamp"],
            "actor_id": payload["actor_id"],
            "actor_role": payload["actor_role"],
            "action": payload["action"],
            "module": payload["module"],
            "resource_type": payload["resource_type"],
            "resource_id": payload["resource_id"],
            "event_category": payload["event_category"],
            "severity": payload["severity"],
            "outcome": payload["outcome"],
            "request_id": payload["request_id"],
            "metadata": payload["metadata"],
            "before_values": payload["before_values"],
            "after_values": payload["after_values"],
            "failure_reason": payload["failure_reason"],
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class AuditService:
    """
    Append-only, hash-chained centralized audit logging & security monitoring service.
    Audit records cannot be modified or deleted through normal application routes.
    """

    _schema_initialized: bool = False
    _write_lock = threading.Lock()
    _monitor_lock = threading.Lock()
    # In-memory sliding window tracker: alert_bucket -> list[epoch]
    MAX_MONITOR_BUCKETS = 5000
    _anomaly_windows: Dict[str, List[float]] = {}
    _alert_cooldowns: Dict[str, float] = {}

    # Configurable anomaly thresholds (events inside 5-minute window)
    WINDOW_SECONDS = 300
    FAILED_LOGIN_ALERT_THRESHOLD = 3
    UNAUTHORIZED_ALERT_THRESHOLD = 5
    RATE_LIMIT_ALERT_THRESHOLD = 3

    @classmethod
    def ensure_audit_logs_table(cls) -> None:
        if cls._schema_initialized:
            return
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id BIGINT AUTO_INCREMENT PRIMARY KEY,
                    event_id CHAR(36) NOT NULL UNIQUE,
                    timestamp DATETIME(6) NOT NULL,
                    actor_id VARCHAR(100) NOT NULL DEFAULT 'SYSTEM',
                    actor_username VARCHAR(100) NULL,
                    actor_role VARCHAR(50) NOT NULL DEFAULT 'SYSTEM',
                    action VARCHAR(64) NOT NULL,
                    module VARCHAR(64) NOT NULL,
                    resource_type VARCHAR(64) NOT NULL DEFAULT '',
                    resource_id VARCHAR(128) NOT NULL DEFAULT '',
                    event_category VARCHAR(48) NOT NULL,
                    severity VARCHAR(16) NOT NULL DEFAULT 'LOW',
                    outcome VARCHAR(16) NOT NULL DEFAULT 'SUCCESS',
                    source_ip VARCHAR(64) NOT NULL DEFAULT 'unknown',
                    user_agent VARCHAR(300) NOT NULL DEFAULT '',
                    request_id VARCHAR(64) NOT NULL DEFAULT '',
                    metadata LONGTEXT NULL,
                    before_values LONGTEXT NULL,
                    after_values LONGTEXT NULL,
                    failure_reason VARCHAR(500) NULL,
                    prev_hash CHAR(64) NOT NULL,
                    record_hash CHAR(64) NOT NULL,
                    INDEX idx_audit_ts (timestamp),
                    INDEX idx_audit_actor (actor_username),
                    INDEX idx_audit_category (event_category),
                    INDEX idx_audit_severity (severity),
                    INDEX idx_audit_outcome (outcome),
                    INDEX idx_audit_module (module),
                    INDEX idx_audit_action (action),
                    INDEX idx_audit_request_id (request_id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )
            conn.commit()
            cls._schema_initialized = True

    @classmethod
    def _build_record(
        cls,
        *,
        action: str,
        module: str,
        event_category: str,
        outcome: str = "SUCCESS",
        severity: str = "LOW",
        actor_id: Optional[Any] = None,
        actor_username: Optional[str] = None,
        actor_role: Optional[str] = None,
        resource_type: str = "",
        resource_id: Optional[Any] = "",
        source_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
        request_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        before_values: Optional[Dict[str, Any]] = None,
        after_values: Optional[Dict[str, Any]] = None,
        failure_reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        ctx = get_request_context()
        now_utc = datetime.now(timezone.utc)
        ts_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

        resolved_actor_id = sanitize_log_value(
            actor_id if actor_id not in (None, "") else (actor_username or "ANONYMOUS"),
            max_len=100,
        )
        resolved_username = sanitize_log_value(actor_username, max_len=100) if actor_username else None
        resolved_role = sanitize_log_value(actor_role or ("SYSTEM" if resolved_actor_id == "SYSTEM" else "PUBLIC"), max_len=50).upper()

        return {
            "event_id": str(uuid.uuid4()),
            "timestamp": ts_iso,
            "_dt_mysql": now_utc.strftime("%Y-%m-%d %H:%M:%S.%f"),
            "actor_id": resolved_actor_id,
            "actor_username": resolved_username,
            "actor_role": resolved_role,
            "action": sanitize_log_value(action, max_len=64).upper(),
            "module": sanitize_log_value(module, max_len=64).upper(),
            "resource_type": sanitize_log_value(resource_type, max_len=64).upper(),
            "resource_id": sanitize_log_value(resource_id, max_len=128),
            "event_category": sanitize_log_value(event_category, max_len=48).upper(),
            "severity": sanitize_log_value(severity, max_len=16).upper(),
            "outcome": sanitize_log_value(outcome, max_len=16).upper(),
            "source_ip": sanitize_log_value(source_ip or ctx.get("source_ip") or "unknown", max_len=64),
            "user_agent": sanitize_log_value(user_agent if user_agent is not None else ctx.get("user_agent", ""), max_len=280),
            "request_id": sanitize_log_value(request_id or ctx.get("request_id") or str(uuid.uuid4()), max_len=64),
            "metadata": redact_sensitive(metadata) if metadata is not None else None,
            "before_values": redact_sensitive(before_values) if before_values is not None else None,
            "after_values": redact_sensitive(after_values) if after_values is not None else None,
            "failure_reason": sanitize_log_value(_sanitize_for_log(failure_reason), max_len=500) if failure_reason else None,
        }

    @classmethod
    def safe_log_event(cls, **kwargs: Any) -> Optional[str]:
        """Non-raising wrapper around log_event that reports audit pipeline failures explicitly."""
        try:
            return cls.log_event(**kwargs)
        except Exception as audit_err:
            app_logger.error(
                f"Critical audit pipeline error while recording action={kwargs.get('action')}: {audit_err}",
                exc_info=True,
            )
            return None

    @classmethod
    def log_event(
        cls,
        *,
        action: str,
        module: str,
        event_category: str,
        outcome: str = "SUCCESS",
        severity: str = "LOW",
        actor_id: Optional[Any] = None,
        actor_username: Optional[str] = None,
        actor_role: Optional[str] = None,
        resource_type: str = "",
        resource_id: Optional[Any] = "",
        source_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
        request_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        before_values: Optional[Dict[str, Any]] = None,
        after_values: Optional[Dict[str, Any]] = None,
        failure_reason: Optional[str] = None,
        _skip_monitor: bool = False,
    ) -> str:
        """
        Persist an immutable, hash-chained audit record to MySQL + rotating audit file,
        and evaluate real-time security anomaly rules. Returns event_id.
        """
        record = cls._build_record(
            action=action,
            module=module,
            event_category=event_category,
            outcome=outcome,
            severity=severity,
            actor_id=actor_id,
            actor_username=actor_username,
            actor_role=actor_role,
            resource_type=resource_type,
            resource_id=resource_id,
            source_ip=source_ip,
            user_agent=user_agent,
            request_id=request_id,
            metadata=metadata,
            before_values=before_values,
            after_values=after_values,
            failure_reason=failure_reason,
        )

        # Write to DB with serialized hash-chaining so prev_hash never races
        db_written = False
        try:
            cls.ensure_audit_logs_table()
            with cls._write_lock:
                with get_db_connection("flight_aggregator") as conn:
                    cur = conn.cursor()
                    cur.execute("SELECT record_hash FROM audit_logs ORDER BY id DESC LIMIT 1")
                    prev_row = cur.fetchone()
                    prev_hash = (
                        (prev_row["record_hash"] if isinstance(prev_row, dict) else prev_row[0])
                        if prev_row
                        else ("0" * 64)
                    )
                    record["prev_hash"] = prev_hash
                    record["record_hash"] = _compute_record_hash(prev_hash, record)

                    cur.execute(
                        """
                        INSERT INTO audit_logs (
                            event_id, timestamp, actor_id, actor_username, actor_role,
                            action, module, resource_type, resource_id, event_category,
                            severity, outcome, source_ip, user_agent, request_id,
                            metadata, before_values, after_values, failure_reason,
                            prev_hash, record_hash
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            record["event_id"],
                            record["_dt_mysql"],
                            record["actor_id"],
                            record["actor_username"],
                            record["actor_role"],
                            record["action"],
                            record["module"],
                            record["resource_type"],
                            record["resource_id"],
                            record["event_category"],
                            record["severity"],
                            record["outcome"],
                            record["source_ip"],
                            record["user_agent"],
                            record["request_id"],
                            json.dumps(record["metadata"], default=str) if record["metadata"] is not None else None,
                            json.dumps(record["before_values"], default=str) if record["before_values"] is not None else None,
                            json.dumps(record["after_values"], default=str) if record["after_values"] is not None else None,
                            record["failure_reason"],
                            record["prev_hash"],
                            record["record_hash"],
                        ),
                    )
                    conn.commit()
                    db_written = True
        except Exception as db_err:
            # Never silently discard critical audit events: log error + continue to rotating file sink
            app_logger.error(f"Audit DB persistence failure for event {record['event_id']}: {db_err}", exc_info=True)
            if "record_hash" not in record:
                record["prev_hash"] = "0" * 64
                record["record_hash"] = _compute_record_hash(record["prev_hash"], record)

        # Dual-sink structured JSON lines rotating file
        try:
            file_payload = {k: v for k, v in record.items() if k != "_dt_mysql"}
            file_payload["db_persisted"] = db_written
            _get_audit_file_logger().info(json.dumps(file_payload, default=str))
        except Exception as file_err:
            app_logger.error(f"Audit file persistence failure for event {record['event_id']}: {file_err}", exc_info=True)

        if not _skip_monitor:
            cls._evaluate_security_alerts(record)

        return record["event_id"]

    @classmethod
    def _evaluate_security_alerts(cls, record: Dict[str, Any]) -> None:
        """Detect anomalous/suspicious patterns and emit HIGH/CRITICAL SECURITY_ALERT events."""
        now = time.time()
        cutoff = now - cls.WINDOW_SECONDS
        ip = record.get("source_ip") or "unknown"
        action = record.get("action", "")
        outcome = record.get("outcome", "")

        trigger: Optional[Tuple[str, str, str, int, int]] = None
        # tuple: (bucket_key, alert_action, severity, threshold, cooldown_secs)
        if action in ("LOGIN_FAILED", "AUTHENTICATION_FAILED") and outcome in ("FAILURE", "BLOCKED"):
            trigger = (f"fail_login:{ip}", "MULTIPLE_FAILED_LOGINS", "HIGH", cls.FAILED_LOGIN_ALERT_THRESHOLD, 120)
        elif action in ("UNAUTHORIZED_ACCESS", "INVALID_TOKEN", "INVALID_API_KEY", "CSRF_BLOCKED", "FORBIDDEN_ACCESS"):
            trigger = (f"unauth:{ip}", "REPEATED_UNAUTHORIZED_REQUESTS", "HIGH", cls.UNAUTHORIZED_ALERT_THRESHOLD, 120)
        elif action == "RATE_LIMIT_EXCEEDED":
            trigger = (f"ratelimit:{ip}", "REPEATED_RATE_LIMIT_VIOLATIONS", "MEDIUM", cls.RATE_LIMIT_ALERT_THRESHOLD, 120)
        elif action in ("UNSUPPORTED_UPLOAD_FORMAT", "OVERSIZED_UPLOAD"):
            trigger = (f"upload:{ip}", "SUSPICIOUS_FILE_UPLOAD", "HIGH", 1, 60)

        if not trigger:
            return

        bucket, alert_action, alert_sev, threshold, cooldown = trigger
        should_emit = False
        count = 0
        with cls._monitor_lock:
            if len(cls._anomaly_windows) >= cls.MAX_MONITOR_BUCKETS:
                stale_win = [
                    k for k, v in cls._anomaly_windows.items()
                    if not v or v[-1] <= cutoff
                ]
                for k in stale_win:
                    cls._anomaly_windows.pop(k, None)
                while len(cls._anomaly_windows) >= cls.MAX_MONITOR_BUCKETS:
                    oldest_key = next(iter(cls._anomaly_windows))
                    cls._anomaly_windows.pop(oldest_key, None)

            if len(cls._alert_cooldowns) >= cls.MAX_MONITOR_BUCKETS:
                stale_cd = [
                    k for k, ts in cls._alert_cooldowns.items()
                    if (now - ts) > cls.WINDOW_SECONDS
                ]
                for k in stale_cd:
                    cls._alert_cooldowns.pop(k, None)
                while len(cls._alert_cooldowns) >= cls.MAX_MONITOR_BUCKETS:
                    oldest_cd = next(iter(cls._alert_cooldowns))
                    cls._alert_cooldowns.pop(oldest_cd, None)

            hits = [t for t in cls._anomaly_windows.get(bucket, []) if t > cutoff]
            hits.append(now)
            cls._anomaly_windows[bucket] = hits
            count = len(hits)
            last_alert = cls._alert_cooldowns.get(bucket, 0.0)
            if count >= threshold and (now - last_alert) >= cooldown:
                cls._alert_cooldowns[bucket] = now
                should_emit = True

        if should_emit:
            app_logger.warning(
                f"SECURITY_MONITOR_ALERT action={alert_action} ip={ip} count={count} in {cls.WINDOW_SECONDS}s"
            )
            cls.log_event(
                action=alert_action,
                module="SECURITY_MONITOR",
                event_category="SECURITY",
                outcome="BLOCKED",
                severity=alert_sev,
                actor_id=record.get("actor_id"),
                actor_username=record.get("actor_username"),
                actor_role=record.get("actor_role"),
                resource_type=record.get("resource_type", ""),
                resource_id=record.get("resource_id", ""),
                source_ip=ip,
                user_agent=record.get("user_agent", ""),
                request_id=record.get("request_id", ""),
                metadata={
                    "trigger_action": action,
                    "events_in_window": count,
                    "window_seconds": cls.WINDOW_SECONDS,
                },
                failure_reason=f"Threshold {threshold} exceeded ({count} events in {cls.WINDOW_SECONDS}s)",
                _skip_monitor=True,
            )

    @classmethod
    def query_logs(
        cls,
        *,
        page: int = 1,
        limit: int = 50,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        actor: Optional[str] = None,
        role: Optional[str] = None,
        module: Optional[str] = None,
        action: Optional[str] = None,
        category: Optional[str] = None,
        severity: Optional[str] = None,
        outcome: Optional[str] = None,
        resource_id: Optional[str] = None,
        search: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Paginated, filtered read-only query of immutable audit_logs."""
        cls.ensure_audit_logs_table()
        page = max(1, int(page))
        limit = min(200, max(5, int(limit)))
        offset = (page - 1) * limit

        where_clauses: List[str] = []
        params: List[Any] = []

        if date_from:
            where_clauses.append("timestamp >= ?")
            params.append(date_from.strip() if len(date_from.strip()) > 10 else f"{date_from.strip()} 00:00:00")
        if date_to:
            where_clauses.append("timestamp <= ?")
            params.append(date_to.strip() if len(date_to.strip()) > 10 else f"{date_to.strip()} 23:59:59.999999")
        if actor:
            esc_actor = escape_like_wildcards(actor)
            where_clauses.append("(actor_username LIKE ? ESCAPE '!' OR actor_id LIKE ? ESCAPE '!')")
            params.extend([f"%{esc_actor}%", f"%{esc_actor}%"])
        if role:
            where_clauses.append("actor_role = ?")
            params.append(role.strip().upper())
        if module:
            where_clauses.append("module = ?")
            params.append(module.strip().upper())
        if action:
            where_clauses.append("action LIKE ? ESCAPE '!'")
            params.append(f"%{escape_like_wildcards(action.upper())}%")
        if category:
            where_clauses.append("event_category = ?")
            params.append(category.strip().upper())
        if severity:
            where_clauses.append("severity = ?")
            params.append(severity.strip().upper())
        if outcome:
            where_clauses.append("outcome = ?")
            params.append(outcome.strip().upper())
        if resource_id:
            where_clauses.append("resource_id LIKE ? ESCAPE '!'")
            params.append(f"%{escape_like_wildcards(resource_id)}%")
        if search:
            q = f"%{escape_like_wildcards(search)}%"
            where_clauses.append(
                "(event_id LIKE ? ESCAPE '!' OR actor_username LIKE ? ESCAPE '!' OR action LIKE ? ESCAPE '!' OR module LIKE ? ESCAPE '!' "
                "OR resource_id LIKE ? ESCAPE '!' OR source_ip LIKE ? ESCAPE '!' OR failure_reason LIKE ? ESCAPE '!')"
            )
            params.extend([q] * 7)

        where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(f"SELECT COUNT(*) AS cnt FROM audit_logs {where_sql}", params)
            total = int(cur.fetchone()["cnt"])

            cur.execute(
                f"""
                SELECT id, event_id, timestamp, actor_id, actor_username, actor_role,
                       action, module, resource_type, resource_id, event_category,
                       severity, outcome, source_ip, user_agent, request_id,
                       metadata, before_values, after_values, failure_reason,
                       prev_hash, record_hash
                FROM audit_logs
                {where_sql}
                ORDER BY id DESC
                LIMIT ? OFFSET ?
                """,
                params + [int(limit), int(offset)],
            )
            rows = []
            for r in cur.fetchall():
                d = dict(r)
                if hasattr(d.get("timestamp"), "strftime"):
                    d["timestamp"] = d["timestamp"].strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                for jf in ("metadata", "before_values", "after_values"):
                    if isinstance(d.get(jf), str):
                        try:
                            d[jf] = json.loads(d[jf])
                        except json.JSONDecodeError as json_err:
                            app_logger.warning(f"Malformed JSON in audit_logs.{jf} for id={d.get('id')}: {json_err}")
                rows.append(d)

        pages = max(1, (total + limit - 1) // limit)
        return {
            "logs": rows,
            "total": total,
            "page": page,
            "limit": limit,
            "pages": pages,
        }

    @classmethod
    def get_security_summary(cls) -> Dict[str, Any]:
        """Compute aggregate KPIs, recent incidents, trends, and hash-chain integrity."""
        cls.ensure_audit_logs_table()
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) AS cnt FROM audit_logs")
            total_events = int(cur.fetchone()["cnt"])

            cur.execute("SELECT COUNT(*) AS cnt FROM audit_logs WHERE action = 'LOGIN_SUCCESS'")
            login_success = int(cur.fetchone()["cnt"])

            cur.execute("SELECT COUNT(*) AS cnt FROM audit_logs WHERE action IN ('LOGIN_FAILED', 'ACCOUNT_LOCKED')")
            login_failed = int(cur.fetchone()["cnt"])

            cur.execute(
                "SELECT COUNT(*) AS cnt FROM audit_logs WHERE outcome IN ('BLOCKED', 'FAILURE') AND event_category = 'SECURITY'"
            )
            unauthorized_attempts = int(cur.fetchone()["cnt"])

            cur.execute("SELECT COUNT(*) AS cnt FROM audit_logs WHERE severity IN ('HIGH', 'CRITICAL')")
            critical_high_incidents = int(cur.fetchone()["cnt"])

            cur.execute(
                """
                SELECT DATE(timestamp) AS day_utc, COUNT(*) AS total_count,
                       SUM(CASE WHEN severity IN ('HIGH', 'CRITICAL') THEN 1 ELSE 0 END) AS alert_count
                FROM audit_logs
                WHERE timestamp >= UTC_TIMESTAMP() - INTERVAL 7 DAY
                GROUP BY DATE(timestamp)
                ORDER BY day_utc ASC
                """
            )
            trends = [
                {
                    "date": str(r["day_utc"]),
                    "total": int(r["total_count"] or 0),
                    "alerts": int(r["alert_count"] or 0),
                }
                for r in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT event_category, COUNT(*) AS cnt
                FROM audit_logs
                GROUP BY event_category
                ORDER BY cnt DESC
                """
            )
            by_category = {r["event_category"]: int(r["cnt"]) for r in cur.fetchall()}

            cur.execute(
                """
                SELECT DISTINCT module FROM audit_logs ORDER BY module ASC
                """
            )
            modules = [r["module"] for r in cur.fetchall() if r.get("module")]

        recent_alerts = cls.query_logs(page=1, limit=15, category="SECURITY")["logs"]
        recent_admin = cls.query_logs(page=1, limit=15, category="ADMIN_ACTIVITY")["logs"]
        integrity = cls.verify_hash_chain(limit=500)

        return {
            "total_events": total_events,
            "login_success": login_success,
            "login_failed": login_failed,
            "unauthorized_attempts": unauthorized_attempts,
            "critical_high_incidents": critical_high_incidents,
            "by_category": by_category,
            "modules": modules,
            "trends_7d": trends,
            "recent_security_alerts": recent_alerts,
            "recent_admin_activity": recent_admin,
            "integrity": integrity,
        }

    @classmethod
    def verify_hash_chain(cls, limit: int = 500) -> Dict[str, Any]:
        """Verify tamper-evident SHA-256 chain across the most recent N audit records."""
        cls.ensure_audit_logs_table()
        limit = min(5000, max(1, int(limit)))
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT id, event_id, timestamp, actor_id, actor_role, action, module,
                       resource_type, resource_id, event_category, severity, outcome,
                       request_id, metadata, before_values, after_values, failure_reason,
                       prev_hash, record_hash
                FROM audit_logs
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            )
            rows = list(reversed([dict(r) for r in cur.fetchall()]))

        if not rows:
            return {"verified": True, "checked_records": 0, "tampered_ids": []}

        tampered_ids: List[int] = []
        expected_prev: Optional[str] = None

        for r in rows:
            ts = r["timestamp"]
            ts_iso = ts.strftime("%Y-%m-%dT%H:%M:%S.%fZ") if hasattr(ts, "strftime") else str(ts)

            def _parse_json(val: Any) -> Any:
                if isinstance(val, str):
                    try:
                        return json.loads(val)
                    except json.JSONDecodeError as json_err:
                        app_logger.warning(f"Audit hash check encountered invalid JSON payload for id={r.get('id')}: {json_err}")
                        return val
                return val

            payload = {
                "event_id": r["event_id"],
                "timestamp": ts_iso,
                "actor_id": r["actor_id"],
                "actor_role": r["actor_role"],
                "action": r["action"],
                "module": r["module"],
                "resource_type": r["resource_type"],
                "resource_id": r["resource_id"],
                "event_category": r["event_category"],
                "severity": r["severity"],
                "outcome": r["outcome"],
                "request_id": r["request_id"],
                "metadata": _parse_json(r.get("metadata")),
                "before_values": _parse_json(r.get("before_values")),
                "after_values": _parse_json(r.get("after_values")),
                "failure_reason": r.get("failure_reason"),
            }
            computed = _compute_record_hash(r["prev_hash"], payload)
            link_ok = True if expected_prev is None else (r["prev_hash"] == expected_prev)
            if computed != r["record_hash"] or not link_ok:
                tampered_ids.append(int(r["id"]))
            expected_prev = r["record_hash"]

        return {
            "verified": len(tampered_ids) == 0,
            "checked_records": len(rows),
            "tampered_ids": tampered_ids,
        }

    @classmethod
    def archive_old_logs(cls, retention_days: int = 90) -> Dict[str, Any]:
        """Archive audit records older than `retention_days` into compressed .jsonl.gz files."""
        cls.ensure_audit_logs_table()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max(1, int(retention_days)))).strftime("%Y-%m-%d %H:%M:%S.%f")
        archive_dir = LOG_DIR / "archive"
        archive_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
        out_path = archive_dir / f"audit_archive_{stamp}.jsonl.gz"

        with cls._write_lock:
            with get_db_connection("flight_aggregator") as conn:
                cur = conn.cursor()
                cur.execute("SELECT * FROM audit_logs WHERE timestamp < ? ORDER BY id ASC", (cutoff,))
                rows = [dict(r) for r in cur.fetchall()]
                if not rows:
                    return {"archived": 0, "archive_file": None}
                with gzip.open(out_path, "wt", encoding="utf-8") as gz:
                    for row in rows:
                        gz.write(json.dumps(row, default=str) + "\n")
                max_id = max(int(r["id"]) for r in rows)
                cur.execute("DELETE FROM audit_logs WHERE id <= ?", (max_id,))
                conn.commit()
        return {"archived": len(rows), "archive_file": str(out_path)}

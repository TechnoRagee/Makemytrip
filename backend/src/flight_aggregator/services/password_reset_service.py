"""
Secure Admin Password Reset Service.

Security properties:
- Uses cryptographically random CSPRNG tokens (`secrets.token_urlsafe(32)`).
- Stores ONLY SHA-256 hashes of tokens in `admin_password_reset_tokens` (never plaintext tokens).
- Short configurable expiration (default 20 minutes, bounded 5-30 minutes).
- Atomic single-use invalidation upon password reset, invalidating other open tokens
  for the account and incrementing `token_version` to revoke all active sessions.
- Rate-limited per email/account and per client IP, returning identical generic
  responses to prevent email enumeration.
- Never includes any password in emails.
"""

from datetime import datetime, timezone
import hashlib
import secrets
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status

from flight_aggregator.core.config import settings
from flight_aggregator.core.db_helper import get_db_connection
from flight_aggregator.core.logging import logger
from flight_aggregator.core.security import hash_password
from flight_aggregator.services.audit_service import AuditService
from flight_aggregator.services.auth_service import AuthService, validate_password_policy

INVALID_LINK = "This reset link is invalid, already used, or expired. Please request a new one."
WINDOW_SECONDS = 15 * 60
MAX_PER_EMAIL, MAX_PER_IP = 3, 10


def _utc_str(epoch_seconds: float) -> str:
    return datetime.fromtimestamp(epoch_seconds, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


class PasswordResetService:
    _schema_initialized: bool = False
    _requests: Dict[str, List[float]] = {}
    _lock = threading.Lock()

    @classmethod
    def ensure_reset_tokens_table(cls) -> None:
        """Ensure admin_users (with email) and admin_password_reset_tokens exist."""
        AuthService._ensure_schema()
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS admin_password_reset_tokens (
                    id BIGINT AUTO_INCREMENT PRIMARY KEY,
                    admin_user_id INT NOT NULL,
                    token_hash CHAR(64) NOT NULL UNIQUE,
                    expires_at DATETIME(6) NOT NULL,
                    used_at DATETIME(6) NULL,
                    requested_ip VARCHAR(64) NULL,
                    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
                    INDEX idx_reset_user_used (admin_user_id, used_at),
                    INDEX idx_reset_expires (expires_at),
                    CONSTRAINT fk_reset_admin_user
                        FOREIGN KEY (admin_user_id) REFERENCES admin_users(id)
                        ON DELETE CASCADE
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )
            conn.commit()
            cls._schema_initialized = True

    @classmethod
    def _ensure_schema(cls) -> None:
        if not cls._schema_initialized:
            cls.ensure_reset_tokens_table()

    @staticmethod
    def hash_token(raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    @classmethod
    def _lookup_active_account(cls, *, email: Optional[str] = None, identifier: Optional[str] = None) -> Optional[Dict[str, Any]]:
        cls._ensure_schema()
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            if email is not None:
                cur.execute(
                    """
                    SELECT id, username, email, role, is_active, token_version
                    FROM admin_users
                    WHERE email IS NOT NULL AND LOWER(email) = LOWER(?) AND is_active = 1
                    LIMIT 1
                    """,
                    (email.strip(),),
                )
            elif identifier is not None:
                clean = identifier.strip()
                cur.execute(
                    """
                    SELECT id, username, email, role, is_active, token_version
                    FROM admin_users
                    WHERE (LOWER(username) = LOWER(?) OR (email IS NOT NULL AND LOWER(email) = LOWER(?)))
                      AND is_active = 1
                    LIMIT 1
                    """,
                    (clean, clean),
                )
            else:
                return None
            row = cur.fetchone()
            return dict(row) if row else None

    @classmethod
    def _issue_token_for_account(cls, account: Dict[str, Any], client_ip: str = "unknown") -> str:
        cls._ensure_schema()
        raw_token = secrets.token_urlsafe(32)
        token_hash = cls.hash_token(raw_token)
        now = time.time()
        expires_str = _utc_str(now + settings.ADMIN_RESET_EXPIRE_MINUTES * 60)
        created_str = _utc_str(now)
        stale_cutoff = _utc_str(now - 24 * 3600)

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(
                "DELETE FROM admin_password_reset_tokens WHERE expires_at < ? OR (used_at IS NOT NULL AND used_at < ?)",
                (stale_cutoff, stale_cutoff),
            )
            cur.execute(
                """
                INSERT INTO admin_password_reset_tokens (admin_user_id, token_hash, expires_at, requested_ip, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (int(account["id"]), token_hash, expires_str, (client_ip or "unknown")[:64], created_str),
            )
            conn.commit()
        return raw_token

    @classmethod
    def create_token(cls, identifier: str, client_ip: str = "unknown") -> Optional[str]:
        """Issue a random single-use token for an active admin looked up by username or email (used by CLI & tests)."""
        if not identifier or not identifier.strip():
            return None
        account = cls._lookup_active_account(identifier=identifier)
        if not account:
            return None
        return cls._issue_token_for_account(account, client_ip=client_ip)

    @classmethod
    def create_token_for_email(cls, email: str, client_ip: str = "unknown") -> Optional[str]:
        """Issue a random single-use token strictly for an active admin matching the registered email."""
        if not email or not email.strip():
            return None
        account = cls._lookup_active_account(email=email)
        if not account:
            return None
        return cls._issue_token_for_account(account, client_ip=client_ip)

    @staticmethod
    def link(token: str) -> str:
        # Fragment ('#') keeps the secret token client-side, never sent in Referer headers or server logs.
        # Host always derives from configured SITE_BASE_URL (or safe localhost default), never untrusted Host headers.
        base = (settings.SITE_BASE_URL or "").strip().rstrip("/") or "http://127.0.0.1:8000"
        return f"{base}/admin/reset-password#{token}"

    @staticmethod
    def email_configured() -> bool:
        return bool(settings.SMTP_HOST.strip() and settings.SMTP_FROM.strip())

    @classmethod
    def check_request_limit(cls, client_ip: str, email: str) -> None:
        """Enforce identical rate limit regardless of whether email matches an account."""
        now = time.time()
        cutoff = now - WINDOW_SECONDS
        clean_email = (email or "").strip().lower()
        keys = ((f"auth:reset:email:{clean_email}", MAX_PER_EMAIL), (f"auth:reset:ip:{client_ip}", MAX_PER_IP))

        from flight_aggregator.cache.sliding_window import redis_window_add, redis_window_hits
        redis_hits = {key: redis_window_hits(key, cutoff) for key, _ in keys}
        if all(v is not None for v in redis_hits.values()):
            if any(len(redis_hits[key]) >= limit for key, limit in keys):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many password reset requests. Please try again later.",
                    headers={"Retry-After": str(WINDOW_SECONDS)},
                )
            for key, _ in keys:
                redis_window_add(key, now, WINDOW_SECONDS)
            return

        with cls._lock:
            if len(cls._requests) > 5000:
                cls._requests = {
                    k: [t for t in v if now - t < WINDOW_SECONDS]
                    for k, v in cls._requests.items()
                    if any(now - t < WINDOW_SECONDS for t in v)
                }
            recent = {key: [t for t in cls._requests.get(key, []) if now - t < WINDOW_SECONDS] for key, _ in keys}
            if any(len(recent[key]) >= limit for key, limit in keys):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many password reset requests. Please try again later.",
                    headers={"Retry-After": str(WINDOW_SECONDS)},
                )
            for key, _ in keys:
                cls._requests[key] = recent[key] + [now]

    @classmethod
    def handle_request(cls, email: str, client_ip: str) -> None:
        """Background handler so execution timing does not reveal whether an email is registered."""
        clean_email = (email or "").strip().lower()
        outcome, reason = "FAILURE", None
        account: Optional[Dict[str, Any]] = None
        try:
            account = cls._lookup_active_account(email=clean_email)
            if not account:
                reason = "unknown_or_inactive_email"
            elif not cls.email_configured():
                reason = "smtp_not_configured"
                logger.warning(
                    "Password reset requested for registered admin email, but SMTP_HOST/SMTP_FROM are not configured."
                )
            else:
                raw_token = cls._issue_token_for_account(account, client_ip=client_ip)
                cls._send(account["email"], account["username"], cls.link(raw_token))
                outcome = "SUCCESS"
        except Exception as exc:
            logger.error(f"Password reset email delivery failed: {exc}")
            reason = f"email_failed: {type(exc).__name__}"

        AuditService.safe_log_event(
            action="PASSWORD_RESET_REQUESTED",
            module="ADMIN_AUTH",
            event_category="SECURITY",
            outcome=outcome,
            severity="MEDIUM",
            actor_id=account["id"] if account else None,
            actor_username=account["username"] if account else None,
            actor_role=account["role"] if account else None,
            resource_type="ADMIN_USER",
            resource_id=str(account["id"]) if account else "UNREGISTERED_EMAIL",
            source_ip=client_ip,
            failure_reason=reason,
        )

    @staticmethod
    def _send(address: str, username: str, link: str) -> None:
        message = EmailMessage()
        message["Subject"] = "Admin Portal Password Reset Request"
        message["From"] = settings.SMTP_FROM
        message["To"] = address
        # Never send passwords or credentials via email — only the single-use time-limited reset URL
        message.set_content(
            f"Hello {username},\n\n"
            f"A password reset was requested for your admin portal account.\n"
            f"Open this one-time link within {settings.ADMIN_RESET_EXPIRE_MINUTES} minutes to set a new password:\n"
            f"{link}\n\n"
            "If you did not request this reset, you can safely ignore this email; your current password remains unchanged.\n"
        )
        mode = settings.SMTP_SECURITY.strip().lower()
        context = ssl.create_default_context()
        connect = (
            (lambda: smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15, context=context))
            if mode == "ssl"
            else (lambda: smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15))
        )
        with connect() as smtp:
            if mode == "starttls":
                smtp.starttls(context=context)
            if settings.SMTP_USER:
                smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            smtp.send_message(message)

    @classmethod
    def reset_password(cls, token: str, new_password: str, client_ip: str) -> None:
        """
        Validate a single-use random reset token (via SHA-256 hash lookup),
        enforce password policy without consuming token on policy failure,
        then atomically consume the token, rotate password hash, and revoke sessions.
        """
        cls._ensure_schema()
        raw_token = (token or "").strip()
        if not raw_token or len(raw_token) < 16 or len(raw_token) > 200:
            AuditService.safe_log_event(
                action="PASSWORD_RESET_FAILED",
                module="ADMIN_AUTH",
                event_category="SECURITY",
                outcome="BLOCKED",
                severity="HIGH",
                resource_type="ADMIN_USER",
                source_ip=client_ip,
                failure_reason="malformed_token",
            )
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=INVALID_LINK)

        token_hash = cls.hash_token(raw_token)
        now_str = _utc_str(time.time())

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT rt.id AS token_id, rt.admin_user_id, rt.expires_at, rt.used_at,
                       au.username, au.email, au.role, au.is_active
                FROM admin_password_reset_tokens rt
                JOIN admin_users au ON au.id = rt.admin_user_id
                WHERE rt.token_hash = ?
                LIMIT 1
                """,
                (token_hash,),
            )
            row = cur.fetchone()

        if not row:
            AuditService.safe_log_event(
                action="PASSWORD_RESET_FAILED",
                module="ADMIN_AUTH",
                event_category="SECURITY",
                outcome="BLOCKED",
                severity="HIGH",
                resource_type="ADMIN_USER",
                source_ip=client_ip,
                failure_reason="unknown_token",
            )
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=INVALID_LINK)

        rec = dict(row)
        expires_at = rec["expires_at"]
        expires_str = expires_at.strftime("%Y-%m-%d %H:%M:%S.%f") if hasattr(expires_at, "strftime") else str(expires_at)

        if rec.get("used_at") is not None or not bool(rec.get("is_active")) or expires_str <= now_str:
            AuditService.safe_log_event(
                action="PASSWORD_RESET_FAILED",
                module="ADMIN_AUTH",
                event_category="SECURITY",
                outcome="BLOCKED",
                severity="HIGH",
                actor_id=rec.get("admin_user_id"),
                actor_username=rec.get("username"),
                resource_type="ADMIN_USER",
                resource_id=str(rec.get("admin_user_id")),
                source_ip=client_ip,
                failure_reason="expired_used_or_inactive_token",
            )
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=INVALID_LINK)

        # Enforce complexity BEFORE consuming the valid single-use token
        validate_password_policy(new_password)
        new_pw_hash = hash_password(new_password)

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(
                """
                UPDATE admin_password_reset_tokens
                SET used_at = ?
                WHERE id = ? AND used_at IS NULL AND expires_at > ?
                """,
                (now_str, int(rec["token_id"]), now_str),
            )
            if cur.rowcount != 1:
                conn.rollback()
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=INVALID_LINK)

            # Invalidate any other outstanding unused tokens for this admin
            cur.execute(
                """
                UPDATE admin_password_reset_tokens
                SET used_at = ?
                WHERE admin_user_id = ? AND used_at IS NULL
                """,
                (now_str, int(rec["admin_user_id"])),
            )

            # Update password hash & increment token_version to revoke all existing sessions
            cur.execute(
                """
                UPDATE admin_users
                SET password_hash = ?, token_version = token_version + 1
                WHERE id = ? AND is_active = 1
                """,
                (new_pw_hash, int(rec["admin_user_id"])),
            )
            if cur.rowcount != 1:
                conn.rollback()
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=INVALID_LINK)

            conn.commit()

        AuthService.clear_failed_attempts(client_ip, str(rec["username"]).lower())
        if rec.get("email"):
            AuthService.clear_failed_attempts(client_ip, str(rec["email"]).lower())

        AuditService.safe_log_event(
            action="PASSWORD_RESET",
            module="ADMIN_AUTH",
            event_category="SECURITY",
            outcome="SUCCESS",
            severity="HIGH",
            actor_id=rec["admin_user_id"],
            actor_username=rec["username"],
            actor_role=rec["role"],
            resource_type="ADMIN_USER",
            resource_id=str(rec["admin_user_id"]),
            source_ip=client_ip,
        )

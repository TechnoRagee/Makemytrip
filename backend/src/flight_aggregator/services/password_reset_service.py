"""
Forgotten admin passwords.

A reset link carries a signed token and nothing is stored for it. The signature covers the account's
current password hash and token version, so a link stops working as soon as it has been used, the
password was changed in any other way, or the account's sessions were revoked.

The link goes to the account's address in ADMIN_RECOVERY_EMAILS (admin accounts have no email address of
their own), or is printed on the server by backend/scripts/reset_admin_password.py.
"""

import hashlib
import hmac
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

INVALID_LINK = "This reset link is invalid, already used or expired. Please request a new one."
WINDOW_SECONDS = 15 * 60
MAX_PER_ACCOUNT, MAX_PER_IP = 3, 10


class PasswordResetService:
    _requests: Dict[str, List[float]] = {}
    _lock = threading.Lock()

    # ------------------------------------------------------------------ links
    @staticmethod
    def _account(column: str, value: Any) -> Optional[Dict[str, Any]]:
        AuthService._ensure_schema()
        with get_db_connection("flight_aggregator") as conn:
            row = conn.execute(
                f"SELECT id, username, role, password_hash, token_version FROM admin_users WHERE {column} = ? AND is_active = 1 LIMIT 1",
                (value,),
            ).fetchone()
            return dict(row) if row else None

    @staticmethod
    def _signature(account: Dict[str, Any], expires: int) -> str:
        text = f"admin-password-reset|{account['id']}|{expires}|{account['token_version']}|{account['password_hash']}"
        return hmac.new(settings.SECRET_KEY.encode(), text.encode(), hashlib.sha256).hexdigest()

    @classmethod
    def create_token(cls, username: str) -> Optional[str]:
        account = cls._account("username", (username or "").strip())
        if not account:
            return None
        expires = int(time.time()) + settings.ADMIN_RESET_EXPIRE_MINUTES * 60
        return f"{account['id']}.{expires}.{cls._signature(account, expires)}"

    @staticmethod
    def link(token: str) -> str:
        # After '#': browsers never send this part, so the token reaches no log, proxy or Referer header.
        # The address comes from the settings, never from the request, which an attacker could forge.
        return f"{settings.SITE_BASE_URL.strip().rstrip('/')}/admin/reset-password#{token}"

    # --------------------------------------------------------------- requests
    @staticmethod
    def email_configured() -> bool:
        return bool(settings.SMTP_HOST and settings.SMTP_FROM and settings.SITE_BASE_URL.strip() and settings.admin_recovery_emails)

    @classmethod
    def check_request_limit(cls, client_ip: str, username: str) -> None:
        """Same answer whether the account exists or not."""
        now = time.time()
        keys = ((f"acct:{username.strip().lower()}", MAX_PER_ACCOUNT), (f"ip:{client_ip}", MAX_PER_IP))
        with cls._lock:
            if len(cls._requests) > 5000:
                cls._requests = {k: v for k, v in cls._requests.items() if v and now - v[-1] < WINDOW_SECONDS}
            recent = {key: [t for t in cls._requests.get(key, []) if now - t < WINDOW_SECONDS] for key, _ in keys}
            if any(len(recent[key]) >= limit for key, limit in keys):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many reset requests. Please try again in 15 minutes.",
                    headers={"Retry-After": str(WINDOW_SECONDS)},
                )
            for key, _ in keys:
                cls._requests[key] = recent[key] + [now]

    @classmethod
    def handle_request(cls, username: str, client_ip: str) -> None:
        """Runs after the response has been sent, so its duration does not reveal whether the account exists."""
        username = username.strip()
        outcome, reason = "FAILURE", None
        try:
            address = settings.admin_recovery_emails.get(username.lower())
            token = cls.create_token(username)
            if not token:
                reason = "unknown_or_inactive_account"
            elif not cls.email_configured() or not address:
                reason = "no_recovery_email_configured"
            else:
                cls._send(address, username, cls.link(token))
                outcome = "SUCCESS"
        except Exception as exc:
            logger.error(f"Password reset email for '{username}' could not be sent: {exc}")
            reason = f"email_failed: {type(exc).__name__}"
        AuditService.safe_log_event(
            action="PASSWORD_RESET_REQUESTED", module="ADMIN_AUTH", event_category="SECURITY", outcome=outcome, severity="MEDIUM",
            actor_username=username, resource_type="ADMIN_USER", resource_id=username, source_ip=client_ip, failure_reason=reason,
        )

    @staticmethod
    def _send(address: str, username: str, link: str) -> None:
        message = EmailMessage()
        message["Subject"] = "Reset your admin password"
        message["From"] = settings.SMTP_FROM
        message["To"] = address
        message.set_content(
            f"A new password was requested for the admin account '{username}'.\n\n"
            f"Open this link within {settings.ADMIN_RESET_EXPIRE_MINUTES} minutes to choose one:\n{link}\n\n"
            "The link works once. If you did not request it, ignore this email; your password has not changed.\n"
        )
        mode = settings.SMTP_SECURITY.strip().lower()
        context = ssl.create_default_context()
        connect = (lambda: smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15, context=context)) if mode == "ssl" else (
            lambda: smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15))
        with connect() as smtp:
            if mode == "starttls":
                smtp.starttls(context=context)
            if settings.SMTP_USER:
                smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            smtp.send_message(message)

    # ------------------------------------------------------------------ reset
    @classmethod
    def reset_password(cls, token: str, new_password: str, client_ip: str) -> None:
        parts = (token or "").strip().split(".")
        account = None
        if len(parts) == 3 and parts[0].isascii() and parts[0].isdigit() and parts[1].isascii() and parts[1].isdigit() and len(parts[0]) < 12 and len(parts[1]) < 12:
            if int(parts[1]) > time.time():
                account = cls._account("id", int(parts[0]))
        if not account or not hmac.compare_digest(parts[2].encode(), cls._signature(account, int(parts[1])).encode()):
            AuditService.safe_log_event(
                action="PASSWORD_RESET_FAILED", module="ADMIN_AUTH", event_category="SECURITY", outcome="BLOCKED", severity="HIGH",
                resource_type="ADMIN_USER", source_ip=client_ip, failure_reason="invalid_or_expired_link",
            )
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=INVALID_LINK)

        validate_password_policy(new_password)
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            # Only if nothing changed since the link was checked: two tabs cannot both use it. The new
            # token_version signs out every existing session.
            cur.execute(
                "UPDATE admin_users SET password_hash = ?, token_version = token_version + 1 "
                "WHERE id = ? AND password_hash = ? AND token_version = ? AND is_active = 1",
                (hash_password(new_password), account["id"], account["password_hash"], account["token_version"]),
            )
            changed = cur.rowcount
            conn.commit()
        if changed != 1:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=INVALID_LINK)
        AuthService.clear_failed_attempts(client_ip, account["username"])
        AuditService.safe_log_event(
            action="PASSWORD_RESET", module="ADMIN_AUTH", event_category="SECURITY", outcome="SUCCESS", severity="HIGH",
            actor_id=account["id"], actor_username=account["username"], actor_role=account["role"],
            resource_type="ADMIN_USER", resource_id=str(account["id"]), source_ip=client_ip,
        )

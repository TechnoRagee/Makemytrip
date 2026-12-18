"""
Admin Authentication & Session Service.
Handles bcrypt password hashing, timing-safe authentication, brute-force lockout,
session version validation (revocation on logout), and audit logging.
"""

import re
import time
import datetime
import threading
from typing import Optional, Dict, Any, List
import bcrypt
from fastapi import HTTPException, status

from flight_aggregator.core.config import settings
from flight_aggregator.core.logging import logger
from flight_aggregator.core.db_helper import get_db_connection
from flight_aggregator.core.security import (
    hash_password,
    verify_password,
    create_admin_access_token,
)
from flight_aggregator.services.audit_service import AuditService

# Dummy hash used when username does not exist to prevent timing-based user enumeration
_DUMMY_BCRYPT_HASH = bcrypt.hashpw(b"dummy-timing-guard-secret", bcrypt.gensalt(rounds=12)).decode("utf-8")


def validate_password_policy(plain_password: str) -> None:
    """Enforce baseline admin password strength (8+ chars, upper, lower, digit)."""
    if not plain_password or len(plain_password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters long.",
        )
    if not (
        re.search(r"[A-Z]", plain_password)
        and re.search(r"[a-z]", plain_password)
        and re.search(r"\d", plain_password)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must contain uppercase, lowercase, and at least one digit.",
        )


class AuthService:
    # Sliding-window failed login attempts: key -> list[float epoch timestamps]
    _failed_attempts: Dict[str, List[float]] = {}
    _attempts_lock = threading.Lock()
    _schema_initialized: bool = False

    @classmethod
    @classmethod
    def ensure_admin_users_table(cls) -> None:
        """Create admin_users table if needed and ensure unique nullable email column exists (MySQL)."""
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS admin_users (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    username VARCHAR(100) UNIQUE NOT NULL,
                    email VARCHAR(254) UNIQUE NULL,
                    display_name VARCHAR(150) NULL,
                    password_hash VARCHAR(255) NOT NULL,
                    role VARCHAR(50) NOT NULL DEFAULT 'admin',
                    is_active TINYINT(1) NOT NULL DEFAULT 1,
                    token_version INT NOT NULL DEFAULT 1,
                    last_login DATETIME NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )
            cur.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'admin_users'
                  AND COLUMN_NAME = 'email'
                """
            )
            col_row = cur.fetchone()
            has_email = int((col_row.get("cnt") if isinstance(col_row, dict) else col_row[0]) or 0) > 0
            if not has_email:
                cur.execute(
                    "ALTER TABLE admin_users ADD COLUMN email VARCHAR(254) NULL AFTER username, ADD UNIQUE INDEX uq_admin_users_email (email)"
                )
            conn.commit()
            cls._schema_initialized = True

    @classmethod
    def _ensure_schema(cls) -> None:
        if not cls._schema_initialized:
            cls.ensure_admin_users_table()

    @classmethod
    def bootstrap_initial_admin_from_env(cls) -> None:
        """
        Optionally seeds an initial admin from ADMIN_INITIAL_USER / ADMIN_INITIAL_PASSWORD
        env vars ONLY if the admin_users table currently has 0 users.
        """
        cls._ensure_schema()
        if not settings.ADMIN_INITIAL_USER or not settings.ADMIN_INITIAL_PASSWORD:
            return
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) AS cnt FROM admin_users")
            row = cur.fetchone()
            count = (row.get("cnt") if isinstance(row, dict) else row[0]) if row else 0
            if count == 0:
                cls.create_or_update_admin(
                    username=settings.ADMIN_INITIAL_USER.strip(),
                    plain_password=settings.ADMIN_INITIAL_PASSWORD,
                    display_name="Primary Administrator",
                    role="superadmin",
                )
                logger.info(f"Bootstrapped initial admin user '{settings.ADMIN_INITIAL_USER.strip()}' from environment.")

    @classmethod
    def count_admin_users(cls) -> int:
        cls._ensure_schema()
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) AS cnt FROM admin_users WHERE is_active = 1")
            row = cur.fetchone()
            return int((row.get("cnt") if isinstance(row, dict) else row[0]) or 0)

    @classmethod
    def create_or_update_admin(
        cls,
        username: str,
        plain_password: str,
        display_name: Optional[str] = None,
        role: str = "admin",
        email: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Creates a new admin user or resets password/role/email if username already exists."""
        cls._ensure_schema()
        clean_user = cls._validate_username(username)
        clean_role = cls._validate_role(role)
        validate_password_policy(plain_password)
        clean_email = cls.validate_email_address(email) if (email is not None and email.strip()) else None

        pw_hash = hash_password(plain_password)
        display = ((display_name or "").strip() or clean_user)[:150]

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute("SELECT id, email, token_version FROM admin_users WHERE username = ? LIMIT 1", (clean_user,))
            existing = cur.fetchone()
            if existing:
                uid = existing.get("id") if isinstance(existing, dict) else existing[0]
                existing_email = existing.get("email") if isinstance(existing, dict) else existing[1]
                ver = int((existing.get("token_version") if isinstance(existing, dict) else existing[2]) or 1) + 1
                next_email = clean_email if clean_email is not None else existing_email
                if next_email:
                    cur.execute(
                        "SELECT id FROM admin_users WHERE LOWER(email) = LOWER(?) AND id != ? LIMIT 1",
                        (next_email, uid),
                    )
                    if cur.fetchone():
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail="An admin account with this email address already exists.",
                        )
                cur.execute(
                    """
                    UPDATE admin_users
                    SET email = ?, password_hash = ?, display_name = ?, role = ?, is_active = 1, token_version = ?
                    WHERE id = ?
                    """,
                    (next_email, pw_hash, display, clean_role, ver, uid),
                )
                conn.commit()
                logger.info(f"Audit: Admin credentials updated for user='{clean_user}' (token_version={ver}).")
                AuditService.log_event(
                    action="USER_UPDATED",
                    module="USER_MANAGEMENT",
                    event_category="USER_MANAGEMENT",
                    outcome="SUCCESS",
                    severity="MEDIUM",
                    actor_id="SYSTEM",
                    actor_role="SYSTEM",
                    resource_type="ADMIN_USER",
                    resource_id=str(uid),
                    metadata={"username": clean_user, "email": next_email, "role": clean_role, "token_version": ver},
                )
                return {
                    "id": uid,
                    "username": clean_user,
                    "email": next_email,
                    "display_name": display,
                    "role": clean_role,
                    "action": "updated",
                }
            else:
                if clean_email:
                    cur.execute("SELECT id FROM admin_users WHERE LOWER(email) = LOWER(?) LIMIT 1", (clean_email,))
                    if cur.fetchone():
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail="An admin account with this email address already exists.",
                        )
                cur.execute(
                    """
                    INSERT INTO admin_users (username, email, display_name, password_hash, role, is_active, token_version)
                    VALUES (?, ?, ?, ?, ?, 1, 1)
                    """,
                    (clean_user, clean_email, display, pw_hash, clean_role),
                )
                uid = cur.lastrowid
                conn.commit()
                logger.info(f"Audit: New admin user created '{clean_user}' (role={clean_role}).")
                AuditService.log_event(
                    action="USER_CREATED",
                    module="USER_MANAGEMENT",
                    event_category="USER_MANAGEMENT",
                    outcome="SUCCESS",
                    severity="MEDIUM",
                    actor_id="SYSTEM",
                    actor_role="SYSTEM",
                    resource_type="ADMIN_USER",
                    resource_id=str(uid),
                    metadata={"username": clean_user, "email": clean_email, "role": clean_role},
                )
                return {
                    "id": uid,
                    "username": clean_user,
                    "email": clean_email,
                    "display_name": display,
                    "role": clean_role,
                    "action": "created",
                }

    @classmethod
    def check_login_rate_limit(cls, client_ip: str, username: str) -> None:
        """Sliding-window brute-force check per (ip, username) and per ip."""
        now = time.time()
        window_seconds = settings.ADMIN_LOGIN_LOCKOUT_MINUTES * 60
        cutoff = now - window_seconds
        max_attempts = settings.ADMIN_LOGIN_MAX_ATTEMPTS

        acct_key = f"auth:fail:acct:{client_ip}:{(username or '').strip().lower()}"
        ip_key = f"auth:fail:ip:{client_ip}"

        from flight_aggregator.cache.sliding_window import redis_window_hits
        acct_hits = redis_window_hits(acct_key, cutoff)
        ip_hits = redis_window_hits(ip_key, cutoff)

        if acct_hits is None or ip_hits is None:
            with cls._attempts_lock:
                if len(cls._failed_attempts) > 5000:
                    cls._failed_attempts = {
                        k: [t for t in v if t > cutoff]
                        for k, v in cls._failed_attempts.items()
                        if any(t > cutoff for t in v)
                    }
                if acct_hits is None:
                    acct_hits = [t for t in cls._failed_attempts.get(acct_key, []) if t > cutoff]
                    cls._failed_attempts[acct_key] = acct_hits
                if ip_hits is None:
                    ip_hits = [t for t in cls._failed_attempts.get(ip_key, []) if t > cutoff]
                    cls._failed_attempts[ip_key] = ip_hits

        if len(acct_hits) >= max_attempts:
            retry_after = max(1, int(window_seconds - (now - acct_hits[0])))
            logger.warning(
                f"Security Alert: Admin login locked out for user='{username}' ip='{client_ip}' ({len(acct_hits)} failed attempts)."
            )
            AuditService.log_event(
                action="ACCOUNT_LOCKED",
                module="ADMIN_AUTH",
                event_category="SECURITY",
                outcome="BLOCKED",
                severity="CRITICAL",
                actor_username=username,
                resource_type="ADMIN_USER",
                resource_id=username,
                source_ip=client_ip,
                metadata={"failed_attempts": len(acct_hits), "retry_after_seconds": retry_after},
                failure_reason="Brute-force account lockout triggered",
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many failed login attempts. Try again in {max(1, retry_after // 60)} minute(s).",
                headers={"Retry-After": str(retry_after)},
            )

        if len(ip_hits) >= max_attempts * 3:
            retry_after = max(1, int(window_seconds - (now - ip_hits[0])))
            logger.warning(f"Security Alert: Admin login IP lockout for ip='{client_ip}' ({len(ip_hits)} attempts).")
            AuditService.log_event(
                action="IP_LOCKED",
                module="ADMIN_AUTH",
                event_category="SECURITY",
                outcome="BLOCKED",
                severity="CRITICAL",
                actor_username=username,
                source_ip=client_ip,
                metadata={"failed_attempts": len(ip_hits), "retry_after_seconds": retry_after},
                failure_reason="Brute-force IP lockout triggered",
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts from this IP. Please try again later.",
                headers={"Retry-After": str(retry_after)},
            )

    @classmethod
    def record_failed_attempt(cls, client_ip: str, username: str) -> None:
        now = time.time()
        window_seconds = settings.ADMIN_LOGIN_LOCKOUT_MINUTES * 60
        acct_key = f"auth:fail:acct:{client_ip}:{(username or '').strip().lower()}"
        ip_key = f"auth:fail:ip:{client_ip}"
        from flight_aggregator.cache.sliding_window import redis_window_add
        acct_ok = redis_window_add(acct_key, now, window_seconds)
        ip_ok = redis_window_add(ip_key, now, window_seconds)
        if not (acct_ok and ip_ok):
            with cls._attempts_lock:
                if not acct_ok:
                    cls._failed_attempts.setdefault(acct_key, []).append(now)
                if not ip_ok:
                    cls._failed_attempts.setdefault(ip_key, []).append(now)

    @classmethod
    def clear_failed_attempts(cls, client_ip: str, username: str) -> None:
        acct_key = f"auth:fail:acct:{client_ip}:{(username or '').strip().lower()}"
        from flight_aggregator.cache.sliding_window import redis_window_clear
        redis_window_clear(acct_key)
        with cls._attempts_lock:
            cls._failed_attempts.pop(acct_key, None)

    @classmethod
    def reset_rate_limits_for_testing(cls) -> None:
        from flight_aggregator.cache.sliding_window import redis_window_clear_prefix
        redis_window_clear_prefix("auth:fail:")
        with cls._attempts_lock:
            cls._failed_attempts.clear()

    @classmethod
    def authenticate_admin(cls, username: str, password: str, client_ip: str) -> Dict[str, Any]:
        """
        Authenticates admin credentials (by username OR registered email) with
        brute-force protection, timing-safe bcrypt, and generic error messages.
        """
        cls._ensure_schema()
        clean_identifier = (username or "").strip()
        rate_key = clean_identifier.lower()
        cls.check_login_rate_limit(client_ip, rate_key)

        invalid_exc = HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid User ID, email, or password",
        )

        if not clean_identifier or not password:
            cls.record_failed_attempt(client_ip, rate_key)
            verify_password("timing-pad", _DUMMY_BCRYPT_HASH)
            logger.warning(f"Audit: Failed admin login (empty credentials) from ip='{client_ip}'")
            AuditService.log_event(
                action="LOGIN_FAILED",
                module="ADMIN_AUTH",
                event_category="AUTHENTICATION",
                outcome="FAILURE",
                severity="MEDIUM",
                actor_username=clean_identifier or "EMPTY",
                source_ip=client_ip,
                failure_reason="empty_credentials",
            )
            raise invalid_exc

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT id, username, email, display_name, password_hash, role, is_active, token_version
                FROM admin_users
                WHERE LOWER(username) = LOWER(?)
                   OR (email IS NOT NULL AND LOWER(email) = LOWER(?))
                LIMIT 1
                """,
                (clean_identifier, clean_identifier),
            )
            row = cur.fetchone()

            if not row:
                cls.record_failed_attempt(client_ip, rate_key)
                verify_password(password, _DUMMY_BCRYPT_HASH)
                logger.warning(f"Audit: Failed admin login for unknown identifier='{clean_identifier}' from ip='{client_ip}'")
                AuditService.log_event(
                    action="LOGIN_FAILED",
                    module="ADMIN_AUTH",
                    event_category="AUTHENTICATION",
                    outcome="FAILURE",
                    severity="MEDIUM",
                    actor_username=clean_identifier,
                    resource_type="ADMIN_USER",
                    resource_id=clean_identifier,
                    source_ip=client_ip,
                    failure_reason="unknown_user",
                )
                raise invalid_exc

            uid = int(row.get("id") if isinstance(row, dict) else row[0])
            uname = row.get("username") if isinstance(row, dict) else row[1]
            uemail = row.get("email") if isinstance(row, dict) else row[2]
            dname = row.get("display_name") if isinstance(row, dict) else row[3]
            pw_hash = row.get("password_hash") if isinstance(row, dict) else row[4]
            role = row.get("role") if isinstance(row, dict) else row[5]
            is_active = bool(row.get("is_active") if isinstance(row, dict) else row[6])
            token_version = int((row.get("token_version") if isinstance(row, dict) else row[7]) or 1)

            password_ok = verify_password(password, pw_hash)
            if not password_ok or not is_active:
                cls.record_failed_attempt(client_ip, rate_key)
                reason = "inactive_account" if (password_ok and not is_active) else "bad_password"
                logger.warning(f"Audit: Failed admin login ({reason}) for user='{uname}' from ip='{client_ip}'")
                AuditService.log_event(
                    action="LOGIN_FAILED",
                    module="ADMIN_AUTH",
                    event_category="AUTHENTICATION",
                    outcome="FAILURE",
                    severity="MEDIUM",
                    actor_id=uid,
                    actor_username=uname,
                    actor_role=role,
                    resource_type="ADMIN_USER",
                    resource_id=str(uid),
                    source_ip=client_ip,
                    failure_reason=reason,
                )
                raise invalid_exc

            # Success: clear failed counters & stamp last_login
            cls.clear_failed_attempts(client_ip, rate_key)
            if uname:
                cls.clear_failed_attempts(client_ip, uname.lower())
            now_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            cur.execute("UPDATE admin_users SET last_login = ? WHERE id = ?", (now_str, uid))
            conn.commit()

        token = create_admin_access_token(
            user_id=uid,
            username=uname,
            role=role,
            token_version=token_version,
        )
        logger.info(f"Audit: Successful admin login user='{uname}' role='{role}' ip='{client_ip}'")
        AuditService.log_event(
            action="LOGIN_SUCCESS",
            module="ADMIN_AUTH",
            event_category="AUTHENTICATION",
            outcome="SUCCESS",
            severity="LOW",
            actor_id=uid,
            actor_username=uname,
            actor_role=role,
            resource_type="ADMIN_SESSION",
            resource_id=str(uid),
            source_ip=client_ip,
            metadata={
                "token_version": token_version,
                "login_identifier_type": "email" if "@" in clean_identifier else "username",
            },
        )
        return {
            "token": token,
            "user": {
                "id": uid,
                "username": uname,
                "email": uemail,
                "display_name": dname or uname,
                "role": role,
                "last_login": now_str,
            },
        }

    @classmethod
    def get_active_admin(cls, username: str, token_version: int) -> Optional[Dict[str, Any]]:
        """Validate that an admin user still exists, is active, and token_version matches DB."""
        cls._ensure_schema()
        if not username:
            return None
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT id, username, email, display_name, role, is_active, token_version, last_login
                FROM admin_users
                WHERE username = ?
                LIMIT 1
                """,
                (username,),
            )
            row = cur.fetchone()
            if not row:
                return None

            is_active = bool(row.get("is_active") if isinstance(row, dict) else row[5])
            db_ver = int((row.get("token_version") if isinstance(row, dict) else row[6]) or 1)
            if not is_active or db_ver != int(token_version):
                return None

            return {
                "id": int(row.get("id") if isinstance(row, dict) else row[0]),
                "username": row.get("username") if isinstance(row, dict) else row[1],
                "email": row.get("email") if isinstance(row, dict) else row[2],
                "display_name": (row.get("display_name") if isinstance(row, dict) else row[3]) or username,
                "role": row.get("role") if isinstance(row, dict) else row[4],
                "token_version": db_ver,
                "last_login": row.get("last_login") if isinstance(row, dict) else row[7],
            }

    @classmethod
    def invalidate_admin_sessions(
        cls,
        username: str,
        client_ip: str = "unknown",
        actor_id: Optional[Any] = None,
        actor_role: Optional[str] = None,
    ) -> None:
        """Increment token_version on logout so existing JWT cookies/tokens are immediately revoked."""
        cls._ensure_schema()
        if not username:
            return
        resolved_id = actor_id
        resolved_role = actor_role
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            if resolved_id is None or not resolved_role:
                cur.execute("SELECT id, role FROM admin_users WHERE username = ? LIMIT 1", (username,))
                info = cur.fetchone()
                if info:
                    resolved_id = info.get("id") if isinstance(info, dict) else info[0]
                    resolved_role = info.get("role") if isinstance(info, dict) else info[1]
            cur.execute(
                "UPDATE admin_users SET token_version = token_version + 1 WHERE username = ?",
                (username,),
            )
            conn.commit()
        logger.info(f"Audit: Admin logout & token revocation for user='{username}' ip='{client_ip}'")
        AuditService.log_event(
            action="LOGOUT",
            module="ADMIN_AUTH",
            event_category="AUTHENTICATION",
            outcome="SUCCESS",
            severity="LOW",
            actor_id=resolved_id,
            actor_username=username,
            actor_role=str(resolved_role or "ADMIN").upper(),
            resource_type="ADMIN_SESSION",
            resource_id=str(resolved_id or username),
            source_ip=client_ip,
        )

    @classmethod
    def change_admin_password(
        cls,
        username: str,
        current_password: str,
        new_password: str,
        client_ip: str = "unknown",
    ) -> Dict[str, Any]:
        """Verify current password, enforce complexity, rotate hash, and refresh session token."""
        cls._ensure_schema()
        validate_password_policy(new_password)
        if new_password == current_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="New password must be different from your current password.",
            )

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT id, username, display_name, password_hash, role, is_active, token_version FROM admin_users WHERE username = ? LIMIT 1",
                (username,),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Admin user not found.")

            uid = int(row.get("id") if isinstance(row, dict) else row[0])
            dname = row.get("display_name") if isinstance(row, dict) else row[2]
            pw_hash = row.get("password_hash") if isinstance(row, dict) else row[3]
            role = row.get("role") if isinstance(row, dict) else row[4]
            new_ver = int((row.get("token_version") if isinstance(row, dict) else row[6]) or 1) + 1

            if not verify_password(current_password, pw_hash):
                logger.warning(f"Audit: Failed password change (wrong current password) for user='{username}' ip='{client_ip}'")
                AuditService.log_event(
                    action="PASSWORD_CHANGE_FAILED",
                    module="ADMIN_AUTH",
                    event_category="SECURITY",
                    outcome="FAILURE",
                    severity="MEDIUM",
                    actor_id=uid,
                    actor_username=username,
                    actor_role=role,
                    resource_type="ADMIN_USER",
                    resource_id=str(uid),
                    source_ip=client_ip,
                    failure_reason="incorrect_current_password",
                )
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Current password is incorrect.",
                )

            new_hash = hash_password(new_password)
            cur.execute(
                "UPDATE admin_users SET password_hash = ?, token_version = ? WHERE id = ?",
                (new_hash, new_ver, uid),
            )
            conn.commit()

        new_token = create_admin_access_token(
            user_id=uid,
            username=username,
            role=role,
            token_version=new_ver,
        )
        logger.info(f"Audit: Admin password rotated successfully for user='{username}' ip='{client_ip}'")
        AuditService.log_event(
            action="PASSWORD_CHANGED",
            module="ADMIN_AUTH",
            event_category="AUTHENTICATION",
            outcome="SUCCESS",
            severity="MEDIUM",
            actor_id=uid,
            actor_username=username,
            actor_role=role,
            resource_type="ADMIN_USER",
            resource_id=str(uid),
            source_ip=client_ip,
            metadata={"token_version": new_ver},
        )
        return {
            "token": new_token,
            "user": {
                "id": uid,
                "username": username,
                "display_name": dname or username,
                "role": role,
            },
        }

    ALLOWED_ROLES = {"superadmin", "admin", "editor", "viewer"}

    @staticmethod
    def _validate_username(username: str) -> str:
        clean = (username or "").strip()
        if not re.match(r"^[A-Za-z0-9._-]{3,50}$", clean):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Username must be 3-50 characters and use only letters, numbers, '.', '_', or '-'.",
            )
        return clean

    @staticmethod
    def validate_email_address(email: str) -> str:
        """Validate and normalize an admin email address cleanly."""
        raw = (email or "").strip()
        if not raw or len(raw) > 254 or any(c.isspace() or ord(c) < 32 for c in raw):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Please enter a valid email address.",
            )
        normalized = raw.lower()
        local_part, sep, domain_part = normalized.partition("@")
        if (
            not sep
            or not local_part
            or len(local_part) > 64
            or ".." in normalized
            or not re.match(
                r"^[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$",
                normalized,
            )
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Please enter a valid email address.",
            )
        return normalized

    @classmethod
    def _validate_role(cls, role: str) -> str:
        clean_role = (role or "").strip().lower()
        if clean_role not in cls.ALLOWED_ROLES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid role '{clean_role}'. Allowed roles: {', '.join(sorted(cls.ALLOWED_ROLES))}.",
            )
        return clean_role

    @classmethod
    def _format_user_row(cls, row: Dict[str, Any]) -> Dict[str, Any]:
        def _iso(v: Any) -> Optional[str]:
            return v.isoformat() if hasattr(v, "isoformat") else (str(v) if v else None)

        return {
            "id": int(row["id"]),
            "username": row["username"],
            "email": row.get("email"),
            "display_name": row.get("display_name") or row["username"],
            "role": row.get("role") or "admin",
            "is_active": bool(row.get("is_active")),
            "token_version": int(row.get("token_version") or 1),
            "last_login": _iso(row.get("last_login")),
            "created_at": _iso(row.get("created_at")),
            "updated_at": _iso(row.get("updated_at")),
        }

    @classmethod
    def list_admin_users(cls) -> List[Dict[str, Any]]:
        """List all admin portal accounts without exposing password hashes."""
        cls._ensure_schema()
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT id, username, email, display_name, role, is_active, token_version,
                       last_login, created_at, updated_at
                FROM admin_users
                ORDER BY id ASC
                """
            )
            rows = cur.fetchall()
            return [cls._format_user_row(dict(r)) for r in rows]

    @classmethod
    def create_admin_user(
        cls,
        username: str,
        email: str,
        plain_password: str,
        display_name: Optional[str],
        role: str,
        actor_user: Dict[str, Any],
        client_ip: str = "unknown",
    ) -> Dict[str, Any]:
        """Create a new admin account with policy checks, unique email, privilege-escalation protection, and audit logging."""
        cls._ensure_schema()
        clean_user = cls._validate_username(username)
        clean_email = cls.validate_email_address(email)
        clean_role = cls._validate_role(role)
        validate_password_policy(plain_password)

        actor_role = str(actor_user.get("role") or "admin").lower()
        if clean_role in ("superadmin", "admin") and actor_role != "superadmin":
            AuditService.log_event(
                action="PRIVILEGE_ESCALATION_BLOCKED",
                module="USER_MANAGEMENT",
                event_category="SECURITY",
                outcome="BLOCKED",
                severity="CRITICAL",
                actor_id=actor_user.get("id"),
                actor_username=actor_user.get("username"),
                actor_role=actor_role.upper(),
                resource_type="ADMIN_USER",
                resource_id=clean_user,
                source_ip=client_ip,
                metadata={"requested_role": clean_role},
                failure_reason="Non-superadmin attempted to create an admin/superadmin user",
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only a superadmin can create an admin or superadmin account.",
            )

        display = ((display_name or "").strip() or clean_user)[:150]
        pw_hash = hash_password(plain_password)

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute("SELECT id FROM admin_users WHERE LOWER(username) = LOWER(?) LIMIT 1", (clean_user,))
            if cur.fetchone():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Username '{clean_user}' already exists.",
                )
            cur.execute("SELECT id FROM admin_users WHERE LOWER(email) = LOWER(?) LIMIT 1", (clean_email,))
            if cur.fetchone():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Email '{clean_email}' is already registered to another admin account.",
                )
            cur.execute(
                """
                INSERT INTO admin_users (username, email, display_name, password_hash, role, is_active, token_version)
                VALUES (?, ?, ?, ?, ?, 1, 1)
                """,
                (clean_user, clean_email, display, pw_hash, clean_role),
            )
            uid = int(cur.lastrowid)
            conn.commit()
            cur.execute(
                """
                SELECT id, username, email, display_name, role, is_active, token_version,
                       last_login, created_at, updated_at
                FROM admin_users WHERE id = ?
                """,
                (uid,),
            )
            created_row = cls._format_user_row(dict(cur.fetchone()))

        AuditService.log_event(
            action="USER_CREATED",
            module="USER_MANAGEMENT",
            event_category="USER_MANAGEMENT",
            outcome="SUCCESS",
            severity="MEDIUM",
            actor_id=actor_user.get("id"),
            actor_username=actor_user.get("username"),
            actor_role=actor_role.upper(),
            resource_type="ADMIN_USER",
            resource_id=str(uid),
            source_ip=client_ip,
            after_values={
                "username": clean_user,
                "email": clean_email,
                "display_name": display,
                "role": clean_role,
                "is_active": True,
            },
        )
        return created_row

    @classmethod
    def update_admin_user(
        cls,
        user_id: int,
        display_name: Optional[str],
        role: Optional[str],
        is_active: Optional[bool],
        new_password: Optional[str],
        actor_user: Dict[str, Any],
        client_ip: str = "unknown",
        email: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Update an existing admin user's profile, unique email, role, active state, or reset password."""
        cls._ensure_schema()
        actor_id = int(actor_user.get("id") or 0)
        actor_role = str(actor_user.get("role") or "admin").lower()

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT id, username, email, display_name, role, is_active, token_version,
                       last_login, created_at, updated_at
                FROM admin_users WHERE id = ? LIMIT 1
                """,
                (user_id,),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Admin user not found.")

            target = dict(row)
            target_role = str(target.get("role") or "admin").lower()
            before_state = {
                "email": target.get("email"),
                "display_name": target.get("display_name"),
                "role": target_role,
                "is_active": bool(target.get("is_active")),
            }

            if target_role in ("superadmin", "admin") and actor_role != "superadmin":
                AuditService.log_event(
                    action="PRIVILEGE_ESCALATION_BLOCKED",
                    module="USER_MANAGEMENT",
                    event_category="SECURITY",
                    outcome="BLOCKED",
                    severity="CRITICAL",
                    actor_id=actor_id,
                    actor_username=actor_user.get("username"),
                    actor_role=actor_role.upper(),
                    resource_type="ADMIN_USER",
                    resource_id=str(user_id),
                    source_ip=client_ip,
                    failure_reason="Non-superadmin attempted to modify an admin/superadmin account",
                )
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Only a superadmin can modify an admin or superadmin account.",
                )

            next_role = target_role
            if role is not None:
                next_role = cls._validate_role(role)
                if next_role in ("superadmin", "admin") and actor_role != "superadmin":
                    AuditService.log_event(
                        action="PRIVILEGE_ESCALATION_BLOCKED",
                        module="USER_MANAGEMENT",
                        event_category="SECURITY",
                        outcome="BLOCKED",
                        severity="CRITICAL",
                        actor_id=actor_id,
                        actor_username=actor_user.get("username"),
                        actor_role=actor_role.upper(),
                        resource_type="ADMIN_USER",
                        resource_id=str(user_id),
                        source_ip=client_ip,
                        metadata={"requested_role": next_role},
                        failure_reason="Non-superadmin attempted privilege escalation to admin/superadmin",
                    )
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Only a superadmin can assign the admin or superadmin role.",
                    )

            next_active = bool(target.get("is_active")) if is_active is None else bool(is_active)
            if int(user_id) == actor_id and not next_active:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="You cannot deactivate your own currently signed-in account.",
                )

            if not next_active or (target_role in ("admin", "superadmin") and next_role not in ("admin", "superadmin")):
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM admin_users WHERE is_active = 1 AND role IN ('admin', 'superadmin') AND id != ?",
                    (user_id,),
                )
                remaining_admins = int(cur.fetchone()["cnt"])
                if remaining_admins == 0:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Cannot deactivate or demote the last active administrator.",
                    )

            next_email = target.get("email")
            if email is not None:
                stripped_email = email.strip()
                if stripped_email:
                    next_email = cls.validate_email_address(stripped_email)
                    cur.execute(
                        "SELECT id FROM admin_users WHERE LOWER(email) = LOWER(?) AND id != ? LIMIT 1",
                        (next_email, user_id),
                    )
                    if cur.fetchone():
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail=f"Email '{next_email}' is already registered to another admin account.",
                        )
                elif target.get("email"):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Email address cannot be cleared once assigned.",
                    )

            next_display = (
                (display_name.strip() or target["username"])[:150]
                if display_name is not None
                else (target.get("display_name") or target["username"])
            )

            next_token_version = int(target.get("token_version") or 1)
            set_clauses = ["email = ?", "display_name = ?", "role = ?", "is_active = ?"]
            params: List[Any] = [next_email, next_display, next_role, 1 if next_active else 0]

            pw_reset = False
            if new_password:
                validate_password_policy(new_password)
                set_clauses.append("password_hash = ?")
                params.append(hash_password(new_password))
                pw_reset = True

            if (next_role != target_role) or (not next_active) or pw_reset:
                next_token_version += 1

            set_clauses.append("token_version = ?")
            params.append(next_token_version)
            params.append(user_id)

            cur.execute(f"UPDATE admin_users SET {', '.join(set_clauses)} WHERE id = ?", tuple(params))
            conn.commit()
            cur.execute(
                """
                SELECT id, username, email, display_name, role, is_active, token_version,
                       last_login, created_at, updated_at
                FROM admin_users WHERE id = ?
                """,
                (user_id,),
            )
            updated_row = cls._format_user_row(dict(cur.fetchone()))

        action_name = "USER_UPDATED"
        if before_state["is_active"] and not next_active:
            action_name = "USER_DEACTIVATED"
        elif not before_state["is_active"] and next_active:
            action_name = "USER_ACTIVATED"
        elif pw_reset:
            action_name = "ADMIN_PASSWORD_RESET"

        AuditService.log_event(
            action=action_name,
            module="USER_MANAGEMENT",
            event_category="USER_MANAGEMENT",
            outcome="SUCCESS",
            severity="HIGH" if (next_role != target_role or pw_reset or not next_active) else "MEDIUM",
            actor_id=actor_id,
            actor_username=actor_user.get("username"),
            actor_role=actor_role.upper(),
            resource_type="ADMIN_USER",
            resource_id=str(user_id),
            source_ip=client_ip,
            before_values=before_state,
            after_values={
                "email": next_email,
                "display_name": next_display,
                "role": next_role,
                "is_active": next_active,
                "password_reset": pw_reset,
            },
        )
        return updated_row

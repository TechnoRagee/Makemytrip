"""
FastAPI dependency injection providers.
"""

import hashlib
import hmac
from typing import Dict, Any, Optional
from urllib.parse import urlparse
from fastapi import Depends, Query, Request, Security, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from flight_aggregator.core.config import settings
from flight_aggregator.core.database import get_db_session
from flight_aggregator.core.logging import logger
from flight_aggregator.core.security import (
    bearer_scheme,
    get_api_key_or_token,
    verify_admin_jwt_token,
)
from flight_aggregator.services.auth_service import AuthService


def _extract_admin_token(
    request: Request,
    bearer: Optional[HTTPAuthorizationCredentials] = None,
) -> Optional[str]:
    """Extract admin JWT from HttpOnly cookie first, or Authorization Bearer header."""
    cookie_token = request.cookies.get(settings.ADMIN_COOKIE_NAME)
    if cookie_token:
        return cookie_token
    if bearer and bearer.credentials:
        return bearer.credentials
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return None


CSRF_HEADER_NAME = "X-CSRF-Token"


def compute_admin_csrf_token(session_token: str) -> str:
    """
    Session-bound CSRF token: HMAC(SECRET_KEY, session token).

    The server recomputes it from the HttpOnly session cookie, so the readable CSRF cookie
    is only a carrier for same-origin JavaScript. A token injected/planted in a cookie by an
    attacker can never validate without SECRET_KEY, unlike a plain random double-submit value.
    """
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        b"admin-csrf:v1:" + session_token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def set_admin_csrf_cookie(response, session_token: str) -> None:
    """Expose the session's CSRF token to same-origin JS (deliberately not HttpOnly)."""
    response.set_cookie(
        key=settings.ADMIN_CSRF_COOKIE_NAME,
        value=compute_admin_csrf_token(session_token),
        httponly=False,
        secure=settings.ADMIN_COOKIE_SECURE,
        samesite="strict",
        path="/",
        max_age=settings.ADMIN_SESSION_EXPIRE_MINUTES * 60,
    )


def _block_csrf(request: Request, reason: str, metadata: Dict[str, Any]) -> None:
    logger.warning(f"Security Alert: Blocked admin mutation on {request.url.path}: {reason}")
    try:
        from flight_aggregator.services.audit_service import AuditService
        AuditService.log_event(
            action="CSRF_BLOCKED",
            module="ADMIN_CSRF",
            event_category="SECURITY",
            outcome="BLOCKED",
            severity="HIGH",
            resource_type="HTTP_ENDPOINT",
            resource_id=request.url.path,
            metadata={**metadata, "method": request.method},
            failure_reason=reason,
        )
    except Exception as log_err:
        logger.warning(f"Failed to record CSRF audit event: {log_err}")
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Cross-origin request rejected (CSRF protection).",
    )


def _validate_same_origin_csrf(request: Request, require_token: bool = True) -> None:
    """
    CSRF protection for mutating requests (POST/PUT/PATCH/DELETE).

    Layers, for requests carrying the admin session cookie:
      1. Sec-Fetch-Site must be same-origin/none when present.
      2. Origin (or Referer) is REQUIRED and its host must equal Host; a missing or
         "null" Origin is rejected (a cookie-authenticated browser request always has one).
      3. X-CSRF-Token must equal HMAC(SECRET_KEY, session cookie)  [require_token=True].
    Requests without the session cookie (e.g. login) still get layers 1-2 when the
    headers are present. Bearer-header-only clients are not exposed to cookie CSRF.
    """
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    session_cookie = request.cookies.get(settings.ADMIN_COOKIE_NAME)
    if not session_cookie and request.headers.get("Authorization"):
        return

    sec_fetch_site = (request.headers.get("sec-fetch-site") or "").lower().strip()
    if sec_fetch_site and sec_fetch_site not in ("same-origin", "none"):
        _block_csrf(request, f"Disallowed Sec-Fetch-Site header '{sec_fetch_site}'", {"sec_fetch_site": sec_fetch_site})

    req_host = (request.headers.get("host") or "").lower().strip()
    source_url = request.headers.get("origin") or request.headers.get("referer")
    if session_cookie and (not source_url or source_url.strip().lower() == "null"):
        _block_csrf(request, "Missing or null Origin/Referer on cookie-authenticated mutation", {"origin": source_url or ""})
    if source_url and req_host:
        source_host = (urlparse(source_url).netloc or "").lower().strip()
        if not source_host or source_host != req_host:
            _block_csrf(
                request, "Cross-origin Origin/Referer header mismatch",
                {"origin_host": source_host, "request_host": req_host},
            )

    if session_cookie and require_token:
        supplied = (request.headers.get(CSRF_HEADER_NAME) or "").strip()
        expected = compute_admin_csrf_token(session_cookie)
        if not supplied or not hmac.compare_digest(supplied, expected):
            _block_csrf(request, "Missing or invalid CSRF token", {"csrf_header_present": bool(supplied)})


def try_get_admin_user_from_request(request: Request) -> Optional[Dict[str, Any]]:
    """Non-raising helper used by HTML routes (/admin, /admin/login) to check session validity."""
    token = _extract_admin_token(request)
    if not token:
        return None
    try:
        payload = verify_admin_jwt_token(token)
        username = payload.get("sub")
        ver = payload.get("ver", 1)
        return AuthService.get_active_admin(username, ver)
    except Exception:
        return None


async def require_admin_user(
    request: Request,
    bearer: Optional[HTTPAuthorizationCredentials] = Security(bearer_scheme),
) -> Dict[str, Any]:
    """
    Mandatory dependency protecting all /api/v1/admin/* endpoints.
    Verifies signed JWT session cookie (or Bearer token), DB active status,
    token_version revocation state, and CSRF Origin check on mutations.
    """
    # CSRF check and JWT verification can write audit rows (blocking pymysql): worker thread.
    await run_in_threadpool(_validate_same_origin_csrf, request)
    token = _extract_admin_token(request, bearer)
    if not token:
        from flight_aggregator.services.audit_service import AuditService
        await run_in_threadpool(
            AuditService.safe_log_event,
            action="UNAUTHORIZED_ACCESS",
            module="ADMIN_AUTH",
            event_category="SECURITY",
            outcome="BLOCKED",
            severity="MEDIUM",
            resource_type="ADMIN_ENDPOINT",
            resource_id=request.url.path,
            failure_reason="Missing admin session token",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin authentication required. Please log in.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = await run_in_threadpool(verify_admin_jwt_token, token)
    username = payload.get("sub")
    ver = payload.get("ver", 1)
    admin_user = await run_in_threadpool(AuthService.get_active_admin, username, ver)
    if not admin_user:
        from flight_aggregator.services.audit_service import AuditService
        await run_in_threadpool(
            AuditService.safe_log_event,
            action="SESSION_REVOKED_OR_EXPIRED",
            module="ADMIN_AUTH",
            event_category="SECURITY",
            outcome="BLOCKED",
            severity="MEDIUM",
            actor_username=str(username or ""),
            resource_type="ADMIN_ENDPOINT",
            resource_id=request.url.path,
            failure_reason="Inactive user or revoked token_version",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin session has expired or been revoked. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return admin_user


def require_admin_role(*allowed_roles: str):
    """Reusable RBAC dependency factory enforcing specific admin roles."""
    allowed = {r.lower() for r in allowed_roles}

    async def _role_checker(admin_user: Dict[str, Any] = Depends(require_admin_user)) -> Dict[str, Any]:
        role = str(admin_user.get("role") or "").lower()
        if allowed and role not in allowed:
            from flight_aggregator.services.audit_service import AuditService
            await run_in_threadpool(
                AuditService.safe_log_event,
                action="FORBIDDEN_ACCESS",
                module="RBAC",
                event_category="SECURITY",
                outcome="BLOCKED",
                severity="HIGH",
                actor_id=admin_user.get("id"),
                actor_username=admin_user.get("username"),
                actor_role=role.upper(),
                resource_type="ADMIN_ENDPOINT",
                resource_id=admin_user.get("username", ""),
                metadata={"required_roles": sorted(allowed), "actual_role": role},
                failure_reason="Insufficient role privileges",
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role privileges for this operation.",
            )
        return admin_user

    return _role_checker


async def get_current_client(
    request: Request,
    bearer: Optional[HTTPAuthorizationCredentials] = Security(bearer_scheme),
) -> Dict[str, Any]:
    """Ensures valid API key, Bearer token, or authenticated Admin session cookie is attached."""
    admin_user = await run_in_threadpool(try_get_admin_user_from_request, request)
    if admin_user:
        return {"type": "admin_session", "identity": admin_user["username"], "is_admin": True, "user": admin_user}
    api_key = request.headers.get("X-API-Key")
    return await get_api_key_or_token(api_key=api_key, bearer=bearer)


class PaginationParams:
    def __init__(
        self,
        page: int = Query(1, ge=1, description="Page number"),
        page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    ):
        self.page = page
        self.page_size = page_size

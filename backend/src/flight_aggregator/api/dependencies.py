"""
FastAPI dependency injection providers.
"""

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


def _validate_same_origin_csrf(request: Request) -> None:
    """
    CSRF defense-in-depth for cookie-authenticated mutating requests.
    Checks Sec-Fetch-Site (rejects cross-site/same-site) and validates Origin/Referer host matches Host.
    """
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    # Bearer-header-only clients aren't vulnerable to browser cookie CSRF
    if not request.cookies.get(settings.ADMIN_COOKIE_NAME) and request.headers.get("Authorization"):
        return

    sec_fetch_site = (request.headers.get("sec-fetch-site") or "").lower().strip()
    if sec_fetch_site and sec_fetch_site not in ("same-origin", "none"):
        logger.warning(f"Security Alert: Blocked cross-site admin mutation Sec-Fetch-Site='{sec_fetch_site}'")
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
                metadata={"sec_fetch_site": sec_fetch_site, "method": request.method},
                failure_reason=f"Disallowed Sec-Fetch-Site header '{sec_fetch_site}'",
            )
        except Exception as log_err:
            logger.warning(f"Failed to record CSRF audit event: {log_err}")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-origin request rejected (CSRF protection).",
        )

    req_host = (request.headers.get("host") or "").lower().strip()
    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    source_url = origin or referer
    if source_url and req_host:
        parsed = urlparse(source_url)
        source_host = (parsed.netloc or "").lower().strip()
        if not source_host or source_host != req_host:
            logger.warning(f"Security Alert: Blocked cross-origin admin mutation origin='{source_host}' host='{req_host}'")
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
                    metadata={"origin_host": source_host, "request_host": req_host, "method": request.method},
                    failure_reason="Cross-origin Origin/Referer header mismatch",
                )
            except Exception as log_err:
                logger.warning(f"Failed to record CSRF audit event: {log_err}")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-origin request rejected (CSRF protection).",
            )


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
    _validate_same_origin_csrf(request)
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

    payload = verify_admin_jwt_token(token)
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

"""
Admin Authentication Router:
Handles admin login (with HttpOnly cookie), logout (with server-side token revocation),
current session inspection (/me), and password rotation.
"""

from typing import Optional
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response, status
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from flight_aggregator.core.config import settings
from flight_aggregator.core.security import resolve_client_ip
from flight_aggregator.services.auth_service import AuthService
from flight_aggregator.services.password_reset_service import PasswordResetService
from flight_aggregator.api.dependencies import (
    require_admin_user,
    require_admin_role,
    set_admin_csrf_cookie,
    try_get_admin_user_from_request,
    _validate_same_origin_csrf,
)

router = APIRouter(prefix="/api/v1/admin/auth", tags=["Admin Authentication"])


class AdminLoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=254, description="Admin User ID or Registered Email")
    password: str = Field(..., min_length=1, max_length=200, description="Admin Password")


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=200)
    new_password: str = Field(..., min_length=8, max_length=200)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254, description="Registered Admin Email Address")


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=200)
    new_password: str = Field(..., min_length=8, max_length=200)


class CreateAdminUserRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=50, pattern=r"^[A-Za-z0-9._-]+$")
    email: str = Field(..., min_length=5, max_length=254)
    display_name: Optional[str] = Field(None, max_length=150)
    role: str = Field("admin", pattern=r"^(superadmin|admin|editor|viewer)$")
    password: str = Field(..., min_length=8, max_length=200)


class UpdateAdminUserRequest(BaseModel):
    email: Optional[str] = Field(None, max_length=254)
    display_name: Optional[str] = Field(None, max_length=150)
    role: Optional[str] = Field(None, pattern=r"^(superadmin|admin|editor|viewer)$")
    is_active: Optional[bool] = None
    new_password: Optional[str] = Field(None, min_length=8, max_length=200)


def _set_admin_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.ADMIN_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=settings.ADMIN_COOKIE_SECURE,
        samesite="lax",
        path="/",
        max_age=settings.ADMIN_SESSION_EXPIRE_MINUTES * 60,
    )
    # Every session cookie is issued together with its session-bound CSRF token
    set_admin_csrf_cookie(response, token)


@router.post("/login")
async def admin_login(payload: AdminLoginRequest, request: Request, response: Response):
    """Authenticates admin User ID and password and sets an HttpOnly session cookie."""
    # No session exists yet, so there is no CSRF token to check; Origin/Sec-Fetch-Site still apply
    await run_in_threadpool(_validate_same_origin_csrf, request, require_token=False)
    client_ip = resolve_client_ip(request)
    auth_result = await run_in_threadpool(
        AuthService.authenticate_admin,
        username=payload.username,
        password=payload.password,
        client_ip=client_ip,
    )
    _set_admin_cookie(response, auth_result["token"])
    return {
        "status": "success",
        "message": "Authenticated successfully",
        "user": auth_result["user"],
    }


@router.post("/forgot-password")
async def admin_forgot_password(payload: ForgotPasswordRequest, request: Request, background: BackgroundTasks):
    """
    Accepts a registered admin email address and dispatches a one-time password reset link.
    Always returns the same generic message to prevent email enumeration.
    """
    await run_in_threadpool(_validate_same_origin_csrf, request, require_token=False)
    clean_email = AuthService.validate_email_address(payload.email)
    client_ip = resolve_client_ip(request)
    await run_in_threadpool(PasswordResetService.check_request_limit, client_ip, clean_email)
    background.add_task(PasswordResetService.handle_request, clean_email, client_ip)
    return {
        "status": "success",
        "message": (
            f"If an active admin account is registered with that email address, "
            f"a password reset link has been sent. It is valid for {settings.ADMIN_RESET_EXPIRE_MINUTES} minutes."
        ),
    }


@router.post("/reset-password")
async def admin_reset_password(payload: ResetPasswordRequest, request: Request):
    """Sets a new password with the token of a reset link and signs out all sessions of the account."""
    await run_in_threadpool(_validate_same_origin_csrf, request, require_token=False)
    await run_in_threadpool(PasswordResetService.reset_password, payload.token, payload.new_password, resolve_client_ip(request))
    return {"status": "success", "message": "Your password has been changed. Please sign in."}


@router.post("/logout")
async def admin_logout(request: Request, response: Response):
    """Logs out the admin user, revokes active tokens server-side, and clears cookie."""
    await run_in_threadpool(_validate_same_origin_csrf, request)
    admin_user = await run_in_threadpool(try_get_admin_user_from_request, request)
    if admin_user:
        await run_in_threadpool(
            AuthService.invalidate_admin_sessions,
            username=admin_user["username"],
            client_ip=resolve_client_ip(request),
            actor_id=admin_user.get("id"),
            actor_role=admin_user.get("role"),
        )
    response.delete_cookie(
        key=settings.ADMIN_COOKIE_NAME,
        path="/",
        httponly=True,
        secure=settings.ADMIN_COOKIE_SECURE,
        samesite="lax",
    )
    response.delete_cookie(
        key=settings.ADMIN_CSRF_COOKIE_NAME,
        path="/",
        secure=settings.ADMIN_COOKIE_SECURE,
        samesite="strict",
    )
    return {"status": "success", "message": "Logged out successfully"}


@router.get("/me")
async def admin_me(request: Request, response: Response, admin_user: dict = Depends(require_admin_user)):
    """Returns currently authenticated admin identity (and refreshes the CSRF token cookie)."""
    session_token = request.cookies.get(settings.ADMIN_COOKIE_NAME)
    if session_token:
        # Sessions created before CSRF tokens existed get one here (admin.js calls /me on load)
        set_admin_csrf_cookie(response, session_token)
    return {
        "status": "success",
        "authenticated": True,
        "user": {
            "id": admin_user["id"],
            "username": admin_user["username"],
            "email": admin_user.get("email"),
            "display_name": admin_user["display_name"],
            "role": admin_user["role"],
            "last_login": admin_user.get("last_login"),
        },
    }


@router.post("/change-password")
async def admin_change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    admin_user: dict = Depends(require_admin_user),
):
    """Rotates the authenticated admin's password and issues a fresh session cookie."""
    res = await run_in_threadpool(
        AuthService.change_admin_password,
        username=admin_user["username"],
        current_password=payload.current_password,
        new_password=payload.new_password,
        client_ip=resolve_client_ip(request),
    )
    _set_admin_cookie(response, res["token"])
    return {
        "status": "success",
        "message": "Password updated successfully.",
        "user": res["user"],
    }


@router.get("/users")
async def list_admin_users(
    admin_user: dict = Depends(require_admin_role("superadmin", "admin")),
):
    """Lists admin portal user accounts (excludes credential hashes)."""
    users = await run_in_threadpool(AuthService.list_admin_users)
    return {
        "status": "success",
        "total": len(users),
        "users": users,
    }


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_admin_user(
    payload: CreateAdminUserRequest,
    request: Request,
    admin_user: dict = Depends(require_admin_role("superadmin", "admin")),
):
    """Creates a new admin portal user with password policy and privilege-escalation checks."""
    created = await run_in_threadpool(
        AuthService.create_admin_user,
        username=payload.username,
        email=payload.email,
        plain_password=payload.password,
        display_name=payload.display_name,
        role=payload.role,
        actor_user=admin_user,
        client_ip=resolve_client_ip(request),
    )
    return {
        "status": "success",
        "message": f"User '{created['username']}' created successfully.",
        "user": created,
    }


@router.patch("/users/{user_id}")
async def update_admin_user(
    user_id: int,
    payload: UpdateAdminUserRequest,
    request: Request,
    admin_user: dict = Depends(require_admin_role("superadmin", "admin")),
):
    """Updates an admin portal user's display name, role, active state, or resets password."""
    updated = await run_in_threadpool(
        AuthService.update_admin_user,
        user_id=user_id,
        email=payload.email,
        display_name=payload.display_name,
        role=payload.role,
        is_active=payload.is_active,
        new_password=payload.new_password,
        actor_user=admin_user,
        client_ip=resolve_client_ip(request),
    )
    return {
        "status": "success",
        "message": f"User '{updated['username']}' updated successfully.",
        "user": updated,
    }

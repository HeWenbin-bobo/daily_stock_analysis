# -*- coding: utf-8 -*-
"""Account, session, CAPTCHA and superadmin user-management endpoints."""
from __future__ import annotations

import logging
import os

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from src import auth
from src.services.auth_service import AuthError
from src.services.captcha_service import CaptchaError
from api.deps import get_system_config_service

logger = logging.getLogger(__name__)
router = APIRouter()


class LoginRequest(BaseModel):
    model_config = {"populate_by_name": True}
    username: str = Field(default="admin", max_length=64)
    password: str = Field(default="")
    password_confirm: str | None = Field(default=None, alias="passwordConfirm")
    captcha_id: str = Field(default="", alias="captchaId")
    captcha_answer: str = Field(default="", alias="captchaAnswer")


class ChangePasswordRequest(BaseModel):
    model_config = {"populate_by_name": True}
    current_password: str = Field(default="", alias="currentPassword")
    new_password: str = Field(default="", alias="newPassword")
    new_password_confirm: str = Field(default="", alias="newPasswordConfirm")


class CreateUserRequest(BaseModel):
    model_config = {"populate_by_name": True}
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=8, max_length=256)
    captcha_id: str = Field(default="", alias="captchaId")
    captcha_answer: str = Field(default="", alias="captchaAnswer")


class PasswordResetRequest(BaseModel):
    password: str = Field(min_length=8, max_length=256)


class ActiveRequest(BaseModel):
    active: bool


class AuthSettingsRequest(BaseModel):
    model_config = {"populate_by_name": True}
    auth_enabled: bool = Field(alias="authEnabled")
    password: str = ""
    password_confirm: str | None = Field(default=None, alias="passwordConfirm")
    current_password: str = Field(default="", alias="currentPassword")


def _principal(request: Request):
    return auth.get_current_user(request.cookies.get(auth.COOKIE_NAME, ""))


def _require_superadmin(request: Request):
    principal = _principal(request)
    if principal is None or principal.role != "superadmin":
        raise AuthError("仅唯一超级管理员可以管理用户")
    return principal


def _error(message: str, status: int = 400, code: str = "invalid_request"):
    return JSONResponse(status_code=status, content={"error": code, "message": message})


def _cookie_params(request: Request) -> dict:
    secure = request.url.scheme == "https"
    if os.getenv("TRUST_X_FORWARDED_FOR", "false").lower() == "true":
        secure = request.headers.get("X-Forwarded-Proto", "").lower() == "https"
    try:
        hours = int(os.getenv("ADMIN_SESSION_MAX_AGE_HOURS", str(auth.SESSION_MAX_AGE_HOURS_DEFAULT)))
    except ValueError:
        hours = auth.SESSION_MAX_AGE_HOURS_DEFAULT
    return {"httponly": True, "samesite": "lax", "secure": secure, "path": "/", "max_age": hours * 3600}


def _set_cookie(response: Response, token: str, request: Request) -> None:
    response.set_cookie(auth.COOKIE_NAME, token, **_cookie_params(request))


def _apply_auth_enabled(enabled: bool, request: Request | None = None) -> bool:
    """Persist auth toggle to .env and reload runtime config.

    The multi-user auth settings endpoint no longer exposes this toggle
    (authentication is always on once accounts exist); the helper is kept for
    config-reload regression tests that pin bootstrap env / desktop auth state.
    """
    from src.config import Config, setup_env
    from src.core.config_manager import ConfigManager

    manager_applied = False
    if request is not None:
        try:
            service = get_system_config_service(request)
            service.apply_simple_updates(
                updates=[("ADMIN_AUTH_ENABLED", "true" if enabled else "false")],
                mask_token="******",
            )
            manager_applied = True
        except Exception as exc:
            logger.warning(
                "Failed to apply auth toggle via shared SystemConfigService, falling back: %s",
                exc,
                exc_info=True,
            )
            manager_applied = False

    if not manager_applied:
        try:
            manager = ConfigManager()
            manager.apply_updates(
                updates=[("ADMIN_AUTH_ENABLED", "true" if enabled else "false")],
                sensitive_keys=set(),
                mask_token="******",
            )
            manager_applied = True
        except Exception as exc:
            logger.error("Failed to apply auth toggle via ConfigManager: %s", exc, exc_info=True)
            manager_applied = False

    if not manager_applied:
        return False

    Config.capture_bootstrap_process_env()
    Config.reset_instance(preserve_bootstrap_process_env=True)
    setup_env(override=True)
    auth.refresh_auth_state()
    return True


@router.get("/captcha")
async def get_captcha(action: str = "login"):
    if action not in ("login", "create_user"):
        return _error("不支持的验证码用途", 400, "invalid_captcha_action")
    challenge = auth.get_captcha_service().issue(action)
    return {"id": challenge.id, "image": challenge.image, "expiresIn": challenge.expires_in}


@router.get("/status")
async def auth_status(request: Request):
    enabled = auth.is_auth_enabled()
    principal = _principal(request) if enabled else None
    has_admin = bool(auth.get_auth_service().list_users()) or auth.has_stored_password()
    return {
        "authEnabled": enabled,
        "loggedIn": principal is not None,
        "passwordSet": has_admin if enabled else False,
        "passwordChangeable": enabled,
        "setupState": ("enabled" if has_admin else "setup_required") if enabled else (
            "password_retained" if has_admin else "no_password"
        ),
        "currentUser": (
            {"id": principal.id, "username": principal.username, "role": principal.role}
            if principal else None
        ),
        "registrationEnabled": False,
    }


@router.post("/login")
async def auth_login(request: Request, body: LoginRequest):
    if not auth.is_auth_enabled():
        return _error("尚未配置认证", 400, "auth_disabled")
    if not body.password:
        return _error("请输入密码", 400, "password_required")
    ip = auth.get_client_ip(request)
    if not auth.check_rate_limit(ip):
        return _error("尝试次数过多，请稍后再试", 429, "rate_limited")
    service = auth.get_auth_service()
    try:
        auth.get_captcha_service().verify(body.captcha_id, body.captcha_answer, "login")
    except CaptchaError as exc:
        auth.record_login_failure(ip)
        service.record_audit("login", actor_username=body.username, outcome="failed", detail="invalid_captcha", ip_address=ip)
        return _error(str(exc), 400, "invalid_captcha")
    service = auth.get_auth_service()
    has_admin = bool(service.list_users())
    if not has_admin and auth.has_stored_password():
        # Legacy single-admin install: migrate the existing credential file
        # before authenticating so the old password keeps working unchanged.
        auth.migrate_legacy_admin()
        has_admin = True
    if not has_admin:
        # One-time bootstrap is not public registration: it creates the sole
        # administrator only when the account database is completely empty.
        if not body.password_confirm or body.password != body.password_confirm:
            return _error("首次设置管理员需输入两次相同密码", 400, "password_mismatch")
        try:
            service.ensure_superadmin(body.username or "admin", body.password)
        except AuthError as exc:
            return _error(str(exc), 400, "invalid_bootstrap")
    principal = auth.authenticate_user(body.username or "admin", body.password)
    if principal is None:
        auth.record_login_failure(ip)
        service.record_audit("login", actor_username=body.username, outcome="failed", detail="invalid_credentials", ip_address=ip)
        return _error("账号或密码错误", 401, "invalid_credentials")
    auth.clear_rate_limit(ip)
    service.record_audit("login", actor_user_id=principal.id, actor_username=principal.username, outcome="ok", ip_address=ip)
    token = auth.create_user_session(principal.id)
    response = JSONResponse({"ok": True})
    _set_cookie(response, token, request)
    return response


@router.post("/logout")
async def auth_logout(request: Request):
    principal = _principal(request)
    auth.revoke_user_session(request.cookies.get(auth.COOKIE_NAME, ""))
    if principal is not None:
        auth.get_auth_service().record_audit(
            "logout", actor_user_id=principal.id, actor_username=principal.username,
            ip_address=auth.get_client_ip(request),
        )
    response = Response(status_code=204)
    response.delete_cookie(auth.COOKIE_NAME, path="/")
    return response


@router.post("/change-password")
async def auth_change_password(request: Request, body: ChangePasswordRequest):
    principal = _principal(request)
    if principal is None:
        return _error("请先登录", 401, "unauthorized")
    if body.new_password != body.new_password_confirm:
        return _error("两次输入的新密码不一致", 400, "password_mismatch")
    try:
        auth.get_auth_service().change_password(principal.id, body.current_password, body.new_password)
        auth.get_auth_service().record_audit(
            "change_password", actor_user_id=principal.id, actor_username=principal.username,
            outcome="ok", ip_address=auth.get_client_ip(request),
        )
    except AuthError as exc:
        auth.get_auth_service().record_audit(
            "change_password", actor_user_id=principal.id, actor_username=principal.username,
            outcome="failed", detail=str(exc), ip_address=auth.get_client_ip(request),
        )
        return _error(str(exc), 400, "invalid_password")
    response = Response(status_code=204)
    response.delete_cookie(auth.COOKIE_NAME, path="/")
    return response


@router.get("/users")
async def list_users(request: Request):
    try:
        _require_superadmin(request)
    except AuthError as exc:
        return _error(str(exc), 403, "forbidden")
    return {"users": [
        {"id": user.id, "username": user.username, "role": user.role, "isActive": user.is_active}
        for user in auth.get_auth_service().list_users()
    ]}


@router.post("/users", status_code=201)
async def create_user(request: Request, body: CreateUserRequest):
    try:
        actor = _require_superadmin(request)
    except AuthError as exc:
        return _error(str(exc), 403, "forbidden")
    try:
        auth.get_captcha_service().verify(body.captcha_id, body.captcha_answer, "create_user")
    except CaptchaError as exc:
        return _error(str(exc), 400, "invalid_captcha")
    try:
        user = auth.get_auth_service().create_user(actor.id, body.username, body.password)
    except AuthError as exc:
        return _error(str(exc), 400, "invalid_user")
    auth.get_auth_service().record_audit(
        "create_user", actor_user_id=actor.id, actor_username=actor.username,
        target_user_id=user.id, target_username=user.username,
        ip_address=auth.get_client_ip(request),
    )
    return {"id": user.id, "username": user.username, "role": user.role, "isActive": user.is_active}


@router.post("/users/{user_id}/active")
async def set_user_active(user_id: str, request: Request, body: ActiveRequest):
    try:
        actor = _require_superadmin(request)
        auth.get_auth_service().set_user_active(actor.id, user_id, body.active)
    except AuthError as exc:
        return _error(str(exc), 400, "invalid_operation")
    auth.get_auth_service().record_audit(
        "set_user_active", actor_user_id=actor.id, actor_username=actor.username,
        target_user_id=user_id, detail=f"active={bool(body.active)}",
    )
    return {"ok": True}


@router.post("/users/{user_id}/password")
async def reset_user_password(user_id: str, request: Request, body: PasswordResetRequest):
    try:
        actor = _require_superadmin(request)
        auth.get_auth_service().reset_password(actor.id, user_id, body.password)
    except AuthError as exc:
        return _error(str(exc), 400, "invalid_operation")
    auth.get_auth_service().record_audit(
        "reset_password", actor_user_id=actor.id, actor_username=actor.username,
        target_user_id=user_id,
    )
    return {"ok": True}


@router.delete("/users/{user_id}")
async def delete_user(user_id: str, request: Request):
    try:
        actor = _require_superadmin(request)
        auth.get_auth_service().delete_user(actor.id, user_id)
    except AuthError as exc:
        return _error(str(exc), 400, "invalid_operation")
    auth.get_auth_service().record_audit(
        "delete_user", actor_user_id=actor.id, actor_username=actor.username,
        target_user_id=user_id,
    )
    return Response(status_code=204)


@router.post("/settings")
async def auth_update_settings(request: Request, body: AuthSettingsRequest):
    try:
        _require_superadmin(request)
    except AuthError as exc:
        return _error(str(exc), 403, "forbidden")
    return _error("多用户模式下认证始终开启，不能通过网页关闭", 400, "auth_required")


@router.post("/migrate-legacy")
async def migrate_legacy(request: Request):
    try:
        _require_superadmin(request)
    except AuthError as exc:
        return _error(str(exc), 403, "forbidden")
    admin = auth.migrate_legacy_admin()
    return {"ok": admin is not None}


# Compatibility helpers used by other endpoints and older tests.
def _get_auth_status_dict(request: Request | None = None) -> dict:
    if request is None:
        return {"authEnabled": auth.is_auth_enabled(), "loggedIn": False, "currentUser": None}
    principal = _principal(request)
    return {
        "authEnabled": auth.is_auth_enabled(),
        "loggedIn": principal is not None,
        "currentUser": {"id": principal.id, "username": principal.username, "role": principal.role} if principal else None,
    }

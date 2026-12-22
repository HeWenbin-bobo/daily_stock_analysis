# -*- coding: utf-8 -*-
"""Shared administrator authentication and login forwarding for update_version."""
from __future__ import annotations

import importlib.util
import logging
import os
import sys
import time
from pathlib import Path
from typing import Callable
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware

_ENV_CONFIGURED = False
logger = logging.getLogger(__name__)

# Minimum interval between auth-state refreshes across requests (seconds).
_AUTH_STATE_REFRESH_TTL_SECONDS = 5.0
_AUTH_STATE_LAST_REFRESH = [0.0]

_MAIN_ROOT = Path(__file__).resolve().parents[3]
_AUTH_MODULE_NAME = "dsa_shared_admin_auth"
_PUBLIC_PATHS = frozenset({
    "/health",
    "/ready",
    "/api/v2/health",
    "/api/v1/hot-analysis/health",
    "/api/v2/hot-analysis/health",
})


def _ensure_environment() -> None:
    """Load the same .env used by the extended app before reading auth settings."""
    global _ENV_CONFIGURED
    if _ENV_CONFIGURED:
        return
    from dotenv import load_dotenv

    env_file = os.getenv("ENV_FILE", "").strip()
    load_dotenv(env_file or _MAIN_ROOT / ".env", override=False)
    # Account data can be mounted read-only without making the extended business
    # database read-only as well.
    os.environ.setdefault("DSA_AUTH_DATA_DIR", str(_MAIN_ROOT / "data"))
    # Keep the main root available for src.auth's lazy `from src.config` imports.
    # backend/app.py and hot_analysis loaders temporarily reorder sys.path, so
    # this must be idempotent and run before every authentication decision.
    main_root = str(_MAIN_ROOT)
    if main_root not in sys.path:
        sys.path.append(main_root)
    # Register src without importing src.config yet. The latter pulls in most
    # of the main application and can collide with backend's api/db packages.
    import types

    package = sys.modules.get("src")
    if package is None:
        package = types.ModuleType("src")
        package.__path__ = [str(_MAIN_ROOT / "src")]
        package.__package__ = "src"
        sys.modules["src"] = package
    _ENV_CONFIGURED = True


def load_shared_auth():
    """Load only src.auth, without importing the main application's api package."""
    module = sys.modules.get(_AUTH_MODULE_NAME)
    if module is not None:
        # The main app may rewrite the auth DB (user changes, password resets)
        # between requests. Refresh the cached auth state at most once per
        # TTL instead of on every request to avoid reopening SQLite per call.
        now = time.monotonic()
        if now - _AUTH_STATE_LAST_REFRESH[0] >= _AUTH_STATE_REFRESH_TTL_SECONDS:
            module.refresh_auth_state()
            _AUTH_STATE_LAST_REFRESH[0] = now
        return module
    spec = importlib.util.spec_from_file_location(
        _AUTH_MODULE_NAME, _MAIN_ROOT / "src" / "auth.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("主应用认证模块不可用")
    module = importlib.util.module_from_spec(spec)
    sys.modules[_AUTH_MODULE_NAME] = module
    # backend/app.py prepends its own directory to sys.path; src.auth lazily
    # imports src.config, so the main root must be available as a package root.
    main_root = str(_MAIN_ROOT)
    added_path = main_root not in sys.path
    if added_path:
        sys.path.insert(0, main_root)
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(_AUTH_MODULE_NAME, None)
        if added_path:
            sys.path.remove(main_root)
        raise
    return module


def is_auth_enabled() -> bool:
    _ensure_environment()
    return bool(load_shared_auth().is_auth_enabled())


def login_url(request: Request) -> str:
    target = str(request.url.path)
    if request.url.query:
        target += "?" + request.url.query
    base = os.getenv("DSA_AUTH_UI_URL", "").strip() or "/login"
    separator = "&" if "?" in base else "?"
    return f"{base}{separator}redirect={quote(target, safe='')}"


def _auth_service_url() -> str:
    base_url = os.getenv("DSA_AUTH_SERVICE_URL", "").strip()
    if not base_url:
        base_url = os.getenv("DSA_MAIN_INTERNAL_URL", "http://localhost:8000").strip()
    if not base_url.lower().startswith(("http://", "https://")):
        raise ValueError("DSA_AUTH_SERVICE_URL 必须是 http(s) 地址")
    return base_url.rstrip("/")


async def proxy_auth_request(request: Request, path: str) -> Response:
    """Forward credentials to the main auth API; never log or persist passwords."""
    try:
        base_url = _auth_service_url()
    except ValueError as exc:
        logger.error("登录服务地址配置错误: %s", exc)
        return JSONResponse(
            status_code=503,
            content={"error": "auth_service_unavailable", "message": "登录服务配置错误"},
        )
    body = await request.body()
    headers = {
        name: value
        for name, value in (
            ("content-type", request.headers.get("content-type")),
            ("cookie", request.headers.get("cookie")),
            ("x-forwarded-proto", request.url.scheme),
        )
        if value
    }
    try:
        async with httpx.AsyncClient(
            base_url=base_url, timeout=15.0, trust_env=False
        ) as client:
            upstream = await client.request(
                request.method,
                f"/api/v1/auth/{path}?{request.url.query}",
                content=body,
                headers=headers,
            )
    except httpx.HTTPError as exc:
        logger.warning("主应用登录服务连接失败: %s", type(exc).__name__)
        return JSONResponse(
            status_code=503,
            content={"error": "auth_service_unavailable", "message": "暂时无法连接登录服务，请稍后重试"},
        )
    response = Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type"),
    )
    for value in upstream.headers.get_list("set-cookie"):
        response.headers.append("set-cookie", value)
    return response


def proxy_auth_page(request: Request):
    """Serve the shared React login bundle without exposing the main app."""
    index = _MAIN_ROOT / "apps" / "dsa-web" / "dist-auth" / "index.html"
    if not index.is_file():
        return JSONResponse(
            status_code=503,
            content={"error": "auth_ui_unavailable", "message": "登录页面尚未构建，请先构建主应用前端"},
        )
    from fastapi.responses import FileResponse

    return FileResponse(index, media_type="text/html")


def install_auth_routes(app) -> None:
    from fastapi.staticfiles import StaticFiles

    assets = _MAIN_ROOT / "apps" / "dsa-web" / "dist-auth" / "assets"
    if assets.is_dir():
        # Vite emits `<base>/assets/<file>`; mount the build root at <base>
        # rather than its assets child, otherwise the browser path is doubled.
        app.mount(
            "/dsa-auth-assets",
            StaticFiles(directory=assets.parent),
            name="dsa-auth-assets",
        )
    router = APIRouter()
    for method, path in (
        ("GET", "status"),
        ("GET", "captcha"),
        ("POST", "login"),
        ("POST", "logout"),
        ("POST", "change-password"),
        ("POST", "settings"),
        ("GET", "users"),
        ("POST", "users"),
    ):
        async def forward(request: Request, auth_path: str = path) -> Response:
            return await proxy_auth_request(request, auth_path)

        router.add_api_route(
            f"/api/v1/auth/{path}", forward, methods=[method], include_in_schema=False
        )

    @router.api_route(
        "/api/v1/auth/users/{user_id}/{action}",
        methods=["POST"], include_in_schema=False,
    )
    async def forward_user_action(user_id: str, action: str, request: Request) -> Response:
        if action not in {"active", "password"}:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        return await proxy_auth_request(request, f"users/{quote(user_id, safe='')}/{action}")

    @router.delete("/api/v1/auth/users/{user_id}", include_in_schema=False)
    async def forward_user_delete(user_id: str, request: Request) -> Response:
        return await proxy_auth_request(request, f"users/{quote(user_id, safe='')}")

    @router.get("/login", include_in_schema=False)
    async def login_page(request: Request):
        base_url = os.getenv("DSA_AUTH_UI_URL", "").strip()
        if base_url:
            return RedirectResponse(base_url, status_code=307)
        return proxy_auth_page(request)

    app.include_router(router)


class SharedAuthMiddleware(BaseHTTPMiddleware):
    """Require the shared signed cookie before serving private pages or data."""

    async def dispatch(self, request: Request, call_next: Callable):
        _ensure_environment()
        auth = load_shared_auth()
        if not is_auth_enabled():
            # Ordinary legacy APIs may retain header-based compatibility, but
            # privileged settings use a separate fail-closed guard below.
            request.state.current_user = None
            request.state.user_id = request.headers.get("X-User-Id") or None
            return await call_next(request)

        path = request.url.path.rstrip("/") or "/"
        if path == "/s" or path.startswith("/s/"):
            return await call_next(request)
        if path == "/dsa-auth" or path.startswith("/dsa-auth-assets/"):
            if request.method in ("GET", "HEAD"):
                return await call_next(request)
            return JSONResponse(status_code=404, content={"error": "not_found"})
        if path in _PUBLIC_PATHS or path == "/login" or path.startswith("/api/v1/auth/"):
            return await call_next(request)

        cookie = request.cookies.get(auth.COOKIE_NAME)
        principal = auth.get_current_user(cookie) if cookie else None
        if principal is not None:
            # Identity comes only from the revocable server-side session. A
            # caller cannot select another account with X-User-Id.
            request.state.user_id = principal.id
            request.state.username = principal.username
            request.state.current_user = principal
            return await call_next(request)

        request.state.user_id = None
        if path.startswith("/api/") or path == "/metrics":
            return JSONResponse(
                status_code=401,
                content={"error": "unauthorized", "message": "请先登录后访问"},
            )
        if request.method in ("GET", "HEAD"):
            return RedirectResponse(login_url(request), status_code=307)
        return JSONResponse(
            status_code=401,
            content={"error": "unauthorized", "message": "请先登录后访问"},
        )

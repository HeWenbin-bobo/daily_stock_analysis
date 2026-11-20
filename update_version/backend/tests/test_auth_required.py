# -*- coding: utf-8 -*-
"""Shared administrator session protects the extended application."""
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import shared_auth
from core.shared_auth import SharedAuthMiddleware


@pytest.fixture(autouse=True)
def _enable_test_auth(monkeypatch):
    monkeypatch.setattr(shared_auth, "is_auth_enabled", lambda: True)
    principal = SimpleNamespace(id="admin-id", username="admin", role="superadmin", is_active=True)
    monkeypatch.setattr(
        shared_auth.load_shared_auth(),
        "get_current_user",
        lambda token: principal if token == "valid-test-session" else None,
    )


def _app(tmp_path: Path) -> FastAPI:
    app = FastAPI()
    app.add_middleware(SharedAuthMiddleware)
    called = []

    @app.get("/")
    def index():
        called.append(True)
        return {"private": True}

    @app.get("/assets/app.js")
    def asset():
        called.append(True)
        return {"private": True}

    @app.get("/api/v2/paper/accounts")
    def accounts():
        called.append(True)
        return {"private": True}

    @app.get("/health")
    def health():
        return {"status": "ok"}

    app.state.route_calls = called
    return app


def test_login_page_is_a_real_browser_route(monkeypatch, tmp_path):
    bundle = tmp_path / "apps" / "dsa-web" / "dist-auth"
    bundle.mkdir(parents=True)
    (bundle / "index.html").write_text("<title>账号登录</title>", encoding="utf-8")
    monkeypatch.setattr(shared_auth, "_MAIN_ROOT", tmp_path)
    monkeypatch.delenv("DSA_AUTH_UI_URL", raising=False)
    app = FastAPI()
    shared_auth.install_auth_routes(app)
    response = TestClient(app).get("/login")
    assert response.status_code == 200
    assert "账号登录" in response.text


def test_authentication_is_enabled_by_default(monkeypatch, tmp_path):
    monkeypatch.delenv("ADMIN_AUTH_ENABLED", raising=False)
    monkeypatch.delenv("ENV_FILE", raising=False)
    monkeypatch.setattr(shared_auth, "_ENV_CONFIGURED", True)
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    from src import auth

    monkeypatch.setattr(auth, "_ensure_env_loaded", lambda: None)

    monkeypatch.setattr(auth, "_read_admin_auth_enabled", lambda _path: None)
    auth.refresh_auth_state()
    assert auth.is_auth_enabled() is True


@pytest.mark.parametrize("path", ["/", "/assets/app.js", "/api/v2/paper/accounts"])
def test_missing_or_forged_identity_is_rejected_before_the_route(path):
    app = _app(Path("unused"))
    client = TestClient(app)
    for headers in ({}, {"X-User-Id": "admin"}):
        response = client.get(path, headers=headers, follow_redirects=False)
        assert response.status_code == (401 if path.startswith("/api/") else 307), response.text
        if path.startswith("/api/"):
            assert response.json()["message"] == "请先登录后访问"
        else:
            assert response.headers["location"].startswith("/login?redirect=")
    assert not app.state.route_calls


def test_shared_session_allows_api_and_page():
    app = _app(Path("unused"))
    client = TestClient(app)
    client.cookies.set("dsa_session", "valid-test-session")
    for path in ("/", "/assets/app.js", "/api/v2/paper/accounts"):
        response = client.get(path)
        assert response.status_code == 200, response.text


def test_health_is_public_but_metrics_is_not():
    client = TestClient(_app(Path("unused")))
    assert client.get("/health").status_code == 200
    assert client.get("/metrics").status_code == 401


def test_shared_auth_defaults_to_main_data_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(shared_auth, "_ENV_CONFIGURED", False)
    monkeypatch.setattr(shared_auth, "_MAIN_ROOT", tmp_path)
    monkeypatch.delenv("DSA_AUTH_DATA_DIR", raising=False)
    shared_auth._ensure_environment()
    assert os.environ["DSA_AUTH_DATA_DIR"] == str(tmp_path / "data")


def test_auth_static_mount_matches_vite_urls(monkeypatch, tmp_path):
    bundle = tmp_path / "apps" / "dsa-web" / "dist-auth"
    asset = bundle / "assets" / "index-test.js"
    asset.parent.mkdir(parents=True)
    asset.write_text("console.log('auth')", encoding="utf-8")
    (bundle / "index.html").write_text('<script src="/dsa-auth-assets/assets/index-test.js">', encoding="utf-8")
    monkeypatch.setattr(shared_auth, "_MAIN_ROOT", tmp_path)
    app = FastAPI()
    shared_auth.install_auth_routes(app)
    client = TestClient(app)
    assert client.get("/dsa-auth-assets/assets/index-test.js").status_code == 200
    assert client.get("/dsa-auth-assets/index-test.js").status_code == 404


def test_login_proxy_preserves_cookie_and_does_not_expose_password(monkeypatch):
    app = FastAPI()
    shared_auth.install_auth_routes(app)
    client = TestClient(app)
    monkeypatch.setenv("DSA_AUTH_SERVICE_URL", "http://auth.internal")

    transport = __import__("httpx").ASGITransport(app=_upstream_auth_app())
    original = __import__("httpx").AsyncClient
    def client_factory(**kwargs):
        if kwargs.get("base_url") == "http://auth.internal":
            return original(transport=transport, **kwargs)
        return original(**kwargs)

    monkeypatch.setattr(__import__("httpx"), "AsyncClient", client_factory)
    response = client.post("/api/v1/auth/login", json={"password": "secret-value"})
    assert response.status_code == 200
    assert "dsa_session=signed-value" in response.headers["set-cookie"]
    assert "secret-value" not in response.text


def test_user_action_proxy_forwards_actual_id_and_method(monkeypatch):
    app = FastAPI()
    shared_auth.install_auth_routes(app)
    client = TestClient(app)
    monkeypatch.setenv("DSA_AUTH_SERVICE_URL", "http://auth.internal")
    calls = []

    class Transport:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def request(self, method, url, **_kwargs):
            calls.append((method, url))
            return __import__("httpx").Response(204)

    monkeypatch.setattr(__import__("httpx"), "AsyncClient", lambda **_kwargs: Transport())
    for method, suffix in (
        ("POST", "user-123/active"),
        ("POST", "user-123/password"),
        ("DELETE", "user-123"),
    ):
        response = client.request(method, f"/api/v1/auth/users/{suffix}")
        assert response.status_code == 204
    assert calls == [
        ("POST", "/api/v1/auth/users/user-123/active?"),
        ("POST", "/api/v1/auth/users/user-123/password?"),
        ("DELETE", "/api/v1/auth/users/user-123?"),
    ]


def _upstream_auth_app() -> FastAPI:
    from fastapi.responses import JSONResponse

    app = FastAPI()

    @app.post("/api/v1/auth/login")
    async def login():
        response = JSONResponse({"ok": True})
        response.set_cookie("dsa_session", "signed-value", httponly=True)
        return response

    return app

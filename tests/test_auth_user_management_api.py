"""Authorization regression for user-management routes."""
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src import auth


@pytest.fixture()
def client(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(auth, "_get_data_dir", lambda: tmp_path)
    monkeypatch.setattr(auth, "_is_auth_enabled_from_env", lambda: True)
    auth.refresh_auth_state()
    from api.v1.endpoints.auth import router

    app = FastAPI()
    app.include_router(router, prefix="/api/v1/auth")
    return TestClient(app)


def _captcha(client, action="login"):
    return auth.get_captcha_service().issue_for_test(action, "A2B3C").id


def _login(client, username, password, confirm=False):
    challenge = _captcha(client)
    payload = {
        "username": username, "password": password,
        "captchaId": challenge, "captchaAnswer": "A2B3C",
    }
    if confirm:
        payload["passwordConfirm"] = password
    return client.post("/api/v1/auth/login", json=payload)


def test_first_login_creates_only_the_superadmin_and_captcha_is_required(client):
    assert client.post("/api/v1/auth/login", json={"username": "admin", "password": "password123"}).status_code == 400
    response = _login(client, "admin", "password123", confirm=True)
    assert response.status_code == 200, response.text
    status = client.get("/api/v1/auth/status").json()
    assert status["currentUser"]["username"] == "admin"
    assert status["currentUser"]["role"] == "superadmin"
    assert status["registrationEnabled"] is False


def test_admin_can_create_a_normal_user_with_fresh_captcha(client):
    _login(client, "admin", "password123", confirm=True)
    challenge = _captcha(client, "create_user")
    created = client.post("/api/v1/auth/users", json={
        "username": "alice", "password": "password123",
        "captchaId": challenge, "captchaAnswer": "A2B3C",
    })
    assert created.status_code == 201, created.text
    assert created.json()["role"] == "user"
    assert "password" not in created.text
    assert client.get("/api/v1/auth/users").json()["users"][-1]["username"] == "alice"


def test_regular_user_cannot_manage_accounts_or_disable_auth(client):
    _login(client, "admin", "password123", confirm=True)
    challenge = _captcha(client, "create_user")
    client.post("/api/v1/auth/users", json={
        "username": "alice", "password": "password123",
        "captchaId": challenge, "captchaAnswer": "A2B3C",
    })
    client.post("/api/v1/auth/logout")
    _login(client, "alice", "password123")
    assert client.get("/api/v1/auth/status").json()["currentUser"]["role"] == "user"
    assert client.get("/api/v1/auth/users").status_code == 403
    assert client.post("/api/v1/auth/users", json={"username": "mallory", "password": "password123"}).status_code == 403
    assert client.post("/api/v1/auth/settings", json={"authEnabled": False}).status_code == 403


def test_public_registration_is_not_available(client):
    assert client.post("/api/v1/auth/register", json={"username": "mallory", "password": "password123"}).status_code == 404


def test_logout_revokes_only_this_users_session(client):
    _login(client, "admin", "password123", confirm=True)
    other = TestClient(client.app)
    other.cookies = __import__("httpx").Cookies()
    _login(other, "admin", "password123")
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/status").json()["loggedIn"] is False
    assert other.get("/api/v1/auth/status").json()["loggedIn"] is True

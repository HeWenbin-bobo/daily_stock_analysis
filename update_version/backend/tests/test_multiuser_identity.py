"""Session identity, not X-User-Id, is authoritative in update_version."""
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from core import shared_auth
from src import auth


def test_extension_uses_actual_principal_and_ignores_spoofed_header(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(auth, "_get_data_dir", lambda: tmp_path)
    service = auth.get_auth_service()
    admin = service.ensure_superadmin("admin", "password123")
    user = service.create_user(admin.id, "alice", "password123")
    monkeypatch.setattr(shared_auth, "is_auth_enabled", lambda: True)
    monkeypatch.setattr(shared_auth, "load_shared_auth", lambda: auth)

    app = FastAPI()
    app.add_middleware(shared_auth.SharedAuthMiddleware)

    @app.get("/api/v2/identity")
    def identity(request: Request):
        return {"id": request.state.user_id, "username": request.state.username, "role": request.state.current_user.role}

    client = TestClient(app)
    client.cookies.set(auth.COOKIE_NAME, auth.create_user_session(user.id))
    response = client.get("/api/v2/identity", headers={"X-User-Id": "admin"})
    assert response.status_code == 200
    assert response.json() == {"id": user.id, "username": "alice", "role": "user"}

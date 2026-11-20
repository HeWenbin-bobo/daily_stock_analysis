"""Privileged application operations require the single superadmin."""
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from api.deps import require_superadmin
from src import auth


def test_non_superadmin_cannot_access_global_configuration(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(auth, "_get_data_dir", lambda: tmp_path)
    service = auth.get_auth_service()
    admin = service.ensure_superadmin("admin", "password123")
    user = service.create_user(admin.id, "alice", "password123")
    app = FastAPI()

    @app.get("/admin")
    def admin_endpoint(principal=__import__("fastapi").Depends(require_superadmin)):
        return {"ok": True}

    client = TestClient(app)
    client.cookies.set(auth.COOKIE_NAME, auth.create_user_session(user.id))
    response = client.get("/admin")
    assert response.status_code == 403
    client.cookies.set(auth.COOKIE_NAME, auth.create_user_session(admin.id))
    assert client.get("/admin").status_code == 200

"""The session resolver returns an authenticated principal, not a shared admin."""
from pathlib import Path

import pytest

from src import auth


@pytest.fixture()
def accounts(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(auth, "_get_data_dir", lambda: tmp_path)
    monkeypatch.setattr(auth, "_auth_enabled", True)
    monkeypatch.setattr(auth, "_is_auth_enabled_from_env", lambda: True)
    return auth.get_auth_service()


def test_auth_store_can_be_shared_without_sharing_the_business_database(tmp_path, monkeypatch):
    shared = tmp_path / "shared-auth"
    business = tmp_path / "extended-business"
    monkeypatch.setenv("DSA_AUTH_DATA_DIR", str(shared))
    monkeypatch.setenv("DATABASE_PATH", str(business / "stock_analysis.db"))
    assert auth._get_data_dir() == shared
    assert auth.get_auth_service().db_path == shared / "auth_accounts.db"


def test_legacy_password_is_migrated_without_resetting_it(accounts):
    assert auth.set_initial_password("existing-password") is None
    assert auth.migrate_legacy_admin().username == "admin"
    assert auth.authenticate_user("admin", "existing-password").role == "superadmin"


def test_session_contains_real_user_identity(accounts):
    admin = accounts.ensure_superadmin("admin", "password123")
    user = accounts.create_user(admin.id, "alice", "password123")
    token = auth.create_user_session(user.id)
    principal = auth.get_current_user(token)
    assert principal.id == user.id
    assert principal.username == "alice"
    assert principal.role == "user"


def test_unknown_and_revoked_sessions_fail_closed(accounts):
    assert auth.get_current_user("forged-token") is None
    admin = accounts.ensure_superadmin("admin", "password123")
    token = auth.create_user_session(admin.id)
    auth.revoke_user_session(token)
    assert auth.get_current_user(token) is None

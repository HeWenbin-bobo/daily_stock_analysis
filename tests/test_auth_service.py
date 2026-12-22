"""Tests for durable accounts, roles and per-user session revocation."""
from pathlib import Path

import pytest

from src.services.auth_service import AuthService, AuthError


@pytest.fixture()
def service(tmp_path: Path) -> AuthService:
    return AuthService(tmp_path / "accounts.db")


def test_legacy_admin_is_imported_as_the_only_superadmin(service):
    admin = service.ensure_superadmin("admin", "old-password")
    assert admin.role == "superadmin"
    assert service.authenticate("admin", "old-password").id == admin.id
    assert len([u for u in service.list_users() if u.role == "superadmin"]) == 1
    assert service.ensure_superadmin("admin", "old-password").id == admin.id


def test_only_service_can_create_normal_users_not_a_second_superadmin(service):
    admin = service.ensure_superadmin("admin", "old-password")
    user = service.create_user(admin.id, "Alice", "password123")
    assert user.username == "alice"
    assert user.role == "user"
    assert user.is_active
    with pytest.raises(AuthError, match="唯一超级管理员"):
        service.create_user(admin.id, "second-admin", "password123", role="superadmin")
    with pytest.raises(AuthError, match="已存在"):
        service.create_user(admin.id, " ALICE ", "password123")


def test_user_management_requires_superadmin(service):
    admin = service.ensure_superadmin("admin", "old-password")
    user = service.create_user(admin.id, "alice", "password123")
    with pytest.raises(AuthError, match="超级管理员"):
        service.create_user(user.id, "mallory", "password123")
    with pytest.raises(AuthError, match="超级管理员"):
        service.set_user_active(user.id, admin.id, False)


def test_superadmin_cannot_be_disabled_deleted_or_demoted(service):
    admin = service.ensure_superadmin("admin", "old-password")
    with pytest.raises(AuthError, match="不能禁用"):
        service.set_user_active(admin.id, admin.id, False)
    with pytest.raises(AuthError, match="不能删除"):
        service.delete_user(admin.id, admin.id)
    with pytest.raises(AuthError, match="不能变更"):
        service.change_role(admin.id, admin.id, "user")


def test_each_logout_only_revokes_the_current_session(service):
    admin = service.ensure_superadmin("admin", "old-password")
    first = service.create_session(admin.id)
    second = service.create_session(admin.id)
    assert service.get_principal(first.token).id == admin.id
    service.revoke_session(first.token)
    assert service.get_principal(first.token) is None
    assert service.get_principal(second.token).id == admin.id


def test_disabling_or_resetting_password_revokes_all_user_sessions(service):
    admin = service.ensure_superadmin("admin", "old-password")
    user = service.create_user(admin.id, "alice", "password123")
    token = service.create_session(user.id).token
    service.set_user_active(admin.id, user.id, False)
    assert service.get_principal(token) is None
    assert service.authenticate("alice", "password123") is None
    service.set_user_active(admin.id, user.id, True)
    service.reset_password(admin.id, user.id, "new-password123")
    assert service.authenticate("alice", "new-password123").id == user.id
    assert service.authenticate("alice", "password123") is None


def test_deleting_a_normal_user_revokes_sessions_and_preserves_admin(service):
    admin = service.ensure_superadmin("admin", "old-password")
    user = service.create_user(admin.id, "alice", "password123")
    token = service.create_session(user.id).token
    service.delete_user(admin.id, user.id)
    assert service.get_principal(token) is None
    assert service.authenticate("alice", "password123") is None
    assert service.authenticate("admin", "old-password").id == admin.id


def test_legacy_pbkdf2_hash_is_upgraded_to_argon2_on_login(service, tmp_path):
    import hashlib, secrets

    admin = service.ensure_superadmin("admin", "old-password")
    salt = secrets.token_bytes(32)
    legacy = hashlib.pbkdf2_hmac("sha256", b"old-password", salt, 100_000).hex()
    with service._connect() as conn:
        conn.execute(
            "UPDATE accounts SET salt = ?, password_hash = ? WHERE id = ?",
            (salt.hex(), legacy, admin.id),
        )
    assert service.authenticate("admin", "old-password") is not None
    with service._connect() as conn:
        stored = conn.execute("SELECT password_hash FROM accounts WHERE id = ?", (admin.id,)).fetchone()[0]
    assert stored.startswith("$argon2id$")


def test_expired_sessions_are_purged_on_startup(tmp_path):
    import time

    db_path = tmp_path / "accounts.db"
    service = AuthService(db_path)
    admin = service.ensure_superadmin("admin", "old-password")
    token = service.create_session(admin.id).token
    with service._connect() as conn:
        conn.execute("UPDATE sessions SET expires_at = ?", (int(time.time()) - 30 * 86400,))
    restarted = AuthService(db_path)
    with restarted._connect() as conn:
        remaining = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
    assert remaining == 0
    assert restarted.get_principal(token) is None


def test_password_policy_requires_eight_characters(service):
    admin = service.ensure_superadmin("admin", "old-password")
    with pytest.raises(AuthError, match="至少 8 位"):
        service.create_user(admin.id, "alice", "short7x")
    with pytest.raises(AuthError, match="至少 8 位"):
        service.ensure_superadmin("admin2", "short7x")


def test_auth_audit_log_records_and_filters_actions(service):
    admin = service.ensure_superadmin("admin", "old-password")
    service.record_audit("login", actor_user_id=admin.id, actor_username="admin", outcome="ok", ip_address="127.0.0.1")
    service.record_audit("create_user", actor_user_id=admin.id, actor_username="admin", target_username="alice")
    rows = service.list_audit(action="create_user")
    assert len(rows) == 1
    assert rows[0]["target_username"] == "alice"
    assert len(service.list_audit()) == 2

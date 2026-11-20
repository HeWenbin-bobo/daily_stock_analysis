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

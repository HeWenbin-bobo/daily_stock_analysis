# -*- coding: utf-8 -*-
"""Durable user accounts and opaque, revocable sessions for Web authentication."""
from __future__ import annotations

from contextlib import closing, contextmanager
import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class Account:
    id: str
    username: str
    role: str
    is_active: bool


@dataclass(frozen=True)
class IssuedSession:
    token: str
    expires_at: int


class AuthError(ValueError):
    """An authentication or authorization request cannot be fulfilled."""


class AuthService:
    """Small SQLite auth store; cookies contain random tokens, never passwords."""

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS accounts (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL UNIQUE,
                    role TEXT NOT NULL CHECK(role IN ('superadmin', 'user')),
                    salt TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    session_version INTEGER NOT NULL DEFAULT 1,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    last_login_at INTEGER
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_superadmin
                    ON accounts(role) WHERE role = 'superadmin';
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                    session_version INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    revoked_at INTEGER
                );
                CREATE INDEX IF NOT EXISTS session_user ON sessions(user_id);
                """
            )

    @contextmanager
    def _connect(self):
        conn = self._open_connection()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _open_connection(self):
        conn = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    @staticmethod
    def _hash_password(password: str, salt: bytes) -> str:
        return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100_000).hex()

    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def _account(self, conn, user_id: str) -> Optional[Account]:
        row = conn.execute(
            "SELECT id, username, role, is_active FROM accounts WHERE id = ?", (user_id,)
        ).fetchone()
        return Account(row["id"], row["username"], row["role"], bool(row["is_active"])) if row else None

    def _require_superadmin(self, conn, actor_id: str) -> Account:
        actor = self._account(conn, actor_id)
        if actor is None or not actor.is_active or actor.role != "superadmin":
            raise AuthError("仅唯一超级管理员可以管理用户")
        return actor

    def ensure_superadmin(self, username: str, password: str) -> Account:
        """Idempotent first-run bootstrap; never creates a second administrator."""
        username = self._validate_username(username)
        if len(password) < 6:
            raise AuthError("密码至少 6 位")
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute("SELECT id FROM accounts WHERE role = 'superadmin'").fetchone()
            if existing:
                admin = self._account(conn, existing["id"])
                if admin.username != username:
                    raise AuthError("系统已有唯一超级管理员")
                return admin
            if conn.execute("SELECT 1 FROM accounts WHERE username = ?", (username,)).fetchone():
                raise AuthError("用户名已存在")
            user_id = uuid.uuid4().hex
            salt = secrets.token_bytes(32)
            now = int(time.time())
            conn.execute(
                "INSERT INTO accounts VALUES (?, ?, 'superadmin', ?, ?, 1, 1, ?, ?, NULL)",
                (user_id, username, salt.hex(), self._hash_password(password, salt), now, now),
            )
            return Account(user_id, username, "superadmin", True)

    def import_superadmin(self, username: str, salt_hex: str, hash_hex: str) -> Account:
        """Migrate the legacy PBKDF2 credential without changing the password."""
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute("SELECT id FROM accounts WHERE role = 'superadmin'").fetchone()
            if existing:
                return self._account(conn, existing["id"])
            if conn.execute("SELECT 1 FROM accounts WHERE username = ?", (username,)).fetchone():
                raise AuthError("迁移管理员用户名已被普通账号占用")
            user_id = uuid.uuid4().hex
            now = int(time.time())
            conn.execute(
                "INSERT INTO accounts VALUES (?, ?, 'superadmin', ?, ?, 1, 1, ?, ?, NULL)",
                (user_id, username, salt_hex, hash_hex, now, now),
            )
            return Account(user_id, username, "superadmin", True)

    def authenticate(self, username: str, password: str) -> Optional[Account]:
        username = (username or "").strip().lower()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM accounts WHERE username = ?", (username,)
            ).fetchone()
            if not row or not row["is_active"]:
                return None
            actual = self._hash_password(password, bytes.fromhex(row["salt"]))
            if not hmac.compare_digest(actual, row["password_hash"]):
                return None
            conn.execute("UPDATE accounts SET last_login_at = ? WHERE id = ?", (int(time.time()), row["id"]))
            return self._account(conn, row["id"])

    def create_user(self, actor_id: str, username: str, password: str, role: str = "user") -> Account:
        if role != "user":
            raise AuthError("系统只允许唯一超级管理员，新用户必须为普通角色")
        username = self._validate_username(username)
        if len(password) < 6:
            raise AuthError("密码至少 6 位")
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._require_superadmin(conn, actor_id)
            if conn.execute("SELECT 1 FROM accounts WHERE username = ?", (username,)).fetchone():
                raise AuthError("用户名已存在")
            user_id = uuid.uuid4().hex
            salt = secrets.token_bytes(32)
            now = int(time.time())
            conn.execute(
                "INSERT INTO accounts VALUES (?, ?, 'user', ?, ?, 1, 1, ?, ?, NULL)",
                (user_id, username, salt.hex(), self._hash_password(password, salt), now, now),
            )
            return Account(user_id, username, "user", True)

    @staticmethod
    def _validate_username(username: str) -> str:
        normalized = (username or "").strip().lower()
        if not 2 <= len(normalized) <= 64 or not all(c.isalnum() or c in "_.-" for c in normalized):
            raise AuthError("用户名需为 2-64 位字母、数字、下划线、点或连字符")
        return normalized

    def list_users(self) -> list[Account]:
        with self._connect() as conn:
            rows = conn.execute("SELECT id, username, role, is_active FROM accounts ORDER BY created_at").fetchall()
        return [Account(r["id"], r["username"], r["role"], bool(r["is_active"])) for r in rows]

    def set_user_active(self, actor_id: str, user_id: str, active: bool) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._require_superadmin(conn, actor_id)
            target = self._account(conn, user_id)
            if target is None:
                raise AuthError("用户不存在")
            if target.role == "superadmin" and not active:
                raise AuthError("不能禁用唯一超级管理员")
            conn.execute(
                "UPDATE accounts SET is_active = ?, session_version = session_version + 1, updated_at = ? WHERE id = ?",
                (int(active), int(time.time()), user_id),
            )
            conn.execute("UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", (int(time.time()), user_id))

    def change_role(self, actor_id: str, user_id: str, role: str) -> None:
        with self._lock, self._connect() as conn:
            self._require_superadmin(conn, actor_id)
            target = self._account(conn, user_id)
            if target is None:
                raise AuthError("用户不存在")
            if target.role == "superadmin" or role != "user":
                raise AuthError("不能变更唯一超级管理员角色")

    def delete_user(self, actor_id: str, user_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._require_superadmin(conn, actor_id)
            target = self._account(conn, user_id)
            if target is None:
                return
            if target.role == "superadmin":
                raise AuthError("不能删除唯一超级管理员")
            conn.execute("DELETE FROM accounts WHERE id = ?", (user_id,))

    def reset_password(self, actor_id: str, user_id: str, password: str) -> None:
        if len(password) < 6:
            raise AuthError("密码至少 6 位")
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._require_superadmin(conn, actor_id)
            self._set_password(conn, user_id, password)

    def change_password(self, user_id: str, current: str, new: str) -> None:
        if len(new) < 6:
            raise AuthError("密码至少 6 位")
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (user_id,)).fetchone()
            if not row or not row["is_active"]:
                raise AuthError("账号不可用")
            if not hmac.compare_digest(self._hash_password(current, bytes.fromhex(row["salt"])), row["password_hash"]):
                raise AuthError("当前密码错误")
            self._set_password(conn, user_id, new)

    @staticmethod
    def _set_password(conn, user_id: str, password: str) -> None:
        if not conn.execute("SELECT 1 FROM accounts WHERE id = ?", (user_id,)).fetchone():
            raise AuthError("用户不存在")
        salt = secrets.token_bytes(32)
        now = int(time.time())
        conn.execute(
            "UPDATE accounts SET salt = ?, password_hash = ?, session_version = session_version + 1, updated_at = ? WHERE id = ?",
            (salt.hex(), AuthService._hash_password(password, salt), now, user_id),
        )
        conn.execute("UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", (now, user_id))

    def create_session(self, user_id: str, ttl_hours: int = 24) -> IssuedSession:
        token = secrets.token_urlsafe(48)
        now = int(time.time())
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            account = self._account(conn, user_id)
            if account is None or not account.is_active:
                raise AuthError("账号不可用")
            version = conn.execute("SELECT session_version FROM accounts WHERE id = ?", (user_id,)).fetchone()[0]
            conn.execute(
                "INSERT INTO sessions VALUES (?, ?, ?, ?, NULL)",
                (self._token_hash(token), user_id, version, now + ttl_hours * 3600),
            )
        return IssuedSession(token, now + ttl_hours * 3600)

    def get_principal(self, token: str) -> Optional[Account]:
        if not token:
            return None
        with self._connect() as conn:
            row = conn.execute(
                """SELECT a.id, a.username, a.role, a.is_active
                   FROM sessions s JOIN accounts a ON a.id = s.user_id
                   WHERE s.token_hash = ? AND s.revoked_at IS NULL
                     AND s.expires_at > ? AND a.is_active = 1
                     AND s.session_version = a.session_version""",
                (self._token_hash(token), int(time.time())),
            ).fetchone()
        return Account(row["id"], row["username"], row["role"], True) if row else None

    def revoke_session(self, token: str) -> None:
        if token:
            with self._lock, self._connect() as conn:
                conn.execute("UPDATE sessions SET revoked_at = ? WHERE token_hash = ?", (int(time.time()), self._token_hash(token)))

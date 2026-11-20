# -*- coding: utf-8 -*-
"""
Web admin authentication module.

Single toggle (ADMIN_AUTH_ENABLED) + file-based credentials.
First login sets initial password; supports web change-password and CLI reset.
"""

from __future__ import annotations

import base64
import getpass
import hashlib
import hmac
import logging
import os
import secrets
import sys
import time
from pathlib import Path
from typing import Optional, Tuple

from dotenv import dotenv_values

logger = logging.getLogger(__name__)

COOKIE_NAME = "dsa_session"
PBKDF2_ITERATIONS = 100_000
RATE_LIMIT_WINDOW_SEC = 300
RATE_LIMIT_MAX_FAILURES = 5
SESSION_MAX_AGE_HOURS_DEFAULT = 24
MIN_PASSWORD_LEN = 6

# Lazy-loaded state
_auth_enabled: Optional[bool] = None
_session_secret: Optional[bytes] = None
_password_hash_salt: Optional[bytes] = None
_password_hash_stored: Optional[bytes] = None
_rate_limit: dict[str, Tuple[int, float]] = {}
_rate_limit_lock = None
_auth_service = None
_auth_service_path = None
_captcha_service = None
_captcha_service_path = None


def _get_lock():
    """Lazy init threading lock for rate limit dict."""
    global _rate_limit_lock
    if _rate_limit_lock is None:
        import threading
        _rate_limit_lock = threading.Lock()
    return _rate_limit_lock


def _ensure_env_loaded() -> None:
    """Ensure .env is loaded before reading config."""
    from src.config import setup_env
    setup_env()


def _get_data_dir() -> Path:
    """Return the account data directory, optionally independent of business data."""
    override = os.getenv("DSA_AUTH_DATA_DIR", "").strip()
    if override:
        return Path(override).resolve()
    db_path = os.getenv("DATABASE_PATH", "./data/stock_analysis.db")
    return Path(db_path).resolve().parent


def _get_credential_path() -> Path:
    """Path to stored password hash file."""
    return _get_data_dir() / ".admin_password_hash"


def _read_admin_auth_enabled(env_path: Path) -> Optional[bool]:
    """Read ``ADMIN_AUTH_ENABLED`` from one ``.env`` file, or ``None`` if absent."""
    if not env_path.exists():
        return None
    try:
        values = dotenv_values(env_path)
    except OSError:
        return None
    raw = values.get("ADMIN_AUTH_ENABLED")
    if raw is None:
        return None
    # New deployments are private by default; an explicit false remains the
    # compatibility escape hatch for local-only/API-only installations.
    if not str(raw).strip():
        return True
    return str(raw).strip().lower() in ("true", "1", "yes")


def _is_auth_enabled_from_env() -> bool:
    """Resolve ``ADMIN_AUTH_ENABLED`` from an explicit file, the environment, or ``.env``.

    Precedence matters because the three sources disagree in practice:

    1. An explicitly configured ``ENV_FILE`` wins. It is an operator statement
       about *which* file holds the settings, so it must outrank an ambient
       ``ADMIN_AUTH_ENABLED`` that ``setup_env()`` copied out of some other
       ``.env``.
    2. Otherwise the process environment wins. Docker (``env_file:`` /
       ``--env-file`` / ``docker run -e``) delivers configuration as
       environment variables and ships **no** ``.env`` inside the image; a
       file-only lookup made ``ADMIN_AUTH_ENABLED=true`` silently ineffective
       in every container, leaving the web UI open to anyone who could reach
       the port.
    3. Finally fall back to the repo's own ``.env`` (local runs).

    Local runs are unaffected: ``setup_env()`` loads ``.env`` into the
    environment, so step 2 already sees the value.
    """
    _ensure_env_loaded()

    explicit_env_file = (os.getenv("ENV_FILE") or "").strip()
    if explicit_env_file:
        from_file = _read_admin_auth_enabled(Path(explicit_env_file))
        if from_file is not None:
            return from_file

    from_env = (os.getenv("ADMIN_AUTH_ENABLED") or "").strip().lower()
    if from_env:
        return from_env in ("true", "1", "yes")

    # Authentication must precede the main page on a fresh deployment. Only an
    # explicit ADMIN_AUTH_ENABLED=false disables it, preserving existing installs.
    explicit_disable = _read_admin_auth_enabled(
        Path(__file__).resolve().parent.parent / ".env"
    )
    return explicit_disable is not False


def rotate_session_secret() -> bool:
    """Rotate the session signing secret to invalidate all active sessions."""
    global _session_secret
    data_dir = _get_data_dir()
    secret_path = data_dir / ".session_secret"
    data_dir.mkdir(parents=True, exist_ok=True)
    new_secret = secrets.token_bytes(32)
    try:
        tmp_path = secret_path.with_suffix(".tmp")
        tmp_path.write_bytes(new_secret)
        tmp_path.chmod(0o600)
        tmp_path.replace(secret_path)
        _session_secret = new_secret
        logger.info("Session secret rotated successfully")
        return True
    except OSError as e:
        logger.error("Failed to rotate .session_secret: %s", e)
        return False


def _load_session_secret() -> Optional[bytes]:
    """Load or create session secret."""
    global _session_secret
    if _session_secret is not None:
        return _session_secret

    data_dir = _get_data_dir()
    secret_path = data_dir / ".session_secret"

    try:
        if secret_path.exists():
            _session_secret = secret_path.read_bytes()
            if len(_session_secret) != 32:
                logger.warning("Invalid .session_secret length, regenerating")
                _session_secret = None
                if rotate_session_secret():
                    return _session_secret
                return None
            return _session_secret

        data_dir.mkdir(parents=True, exist_ok=True)
        new_secret = secrets.token_bytes(32)
        try:
            with open(secret_path, "xb") as f:
                f.write(new_secret)
            secret_path.chmod(0o600)
        except FileExistsError:
            _session_secret = secret_path.read_bytes()
        else:
            _session_secret = new_secret
        return _session_secret
    except OSError as e:
        logger.error("Failed to create or read .session_secret: %s", e)
        return None


def _parse_password_hash(value: str) -> Optional[Tuple[bytes, bytes]]:
    """Parse salt_b64:hash_b64. Returns (salt, hash) or None."""
    if not value or ":" not in value:
        return None
    parts = value.strip().split(":", 1)
    if len(parts) != 2:
        return None
    try:
        salt_b64, hash_b64 = parts[0].strip(), parts[1].strip()
        salt = base64.standard_b64decode(salt_b64)
        stored_hash = base64.standard_b64decode(hash_b64)
        if salt and stored_hash:
            return (salt, stored_hash)
    except (ValueError, TypeError):
        pass
    return None


def _verify_password_hash(submitted: str, salt: bytes, stored_hash: bytes) -> bool:
    """Verify submitted password against stored pbkdf2 hash."""
    computed = hashlib.pbkdf2_hmac(
        "sha256",
        submitted.encode("utf-8"),
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
    )
    return hmac.compare_digest(computed, stored_hash)


def _load_credential_from_file() -> bool:
    """Load credential from file into module globals. Returns True if loaded."""
    global _password_hash_salt, _password_hash_stored

    path = _get_credential_path()
    if not path.exists():
        _password_hash_salt = None
        _password_hash_stored = None
        return False

    try:
        raw = path.read_text().strip()
        parsed = _parse_password_hash(raw)
        if parsed is None:
            logger.warning("Invalid .admin_password_hash format, ignoring")
            return False
        _password_hash_salt, _password_hash_stored = parsed
        return True
    except OSError as e:
        logger.error("Failed to read credential file: %s", e)
        return False


def refresh_auth_state() -> None:
    """Reload auth-related state from disk and env."""
    global _auth_enabled, _session_secret, _auth_service, _captcha_service
    _auth_enabled = None
    _session_secret = None
    _auth_service = None
    _captcha_service = None
    _load_credential_from_file()


def is_auth_enabled() -> bool:
    """Return whether admin authentication is enabled (ADMIN_AUTH_ENABLED=true)."""
    global _auth_enabled
    if _auth_enabled is not None:
        return _auth_enabled
    _auth_enabled = _is_auth_enabled_from_env()
    return _auth_enabled


def has_stored_password() -> bool:
    """Return whether a legacy credential or a superadmin account exists."""
    if _load_credential_from_file():
        return True
    return any(user.role == "superadmin" for user in get_auth_service().list_users())


def get_auth_service():
    """Return the process-local account store bound to the configured data dir."""
    global _auth_service, _auth_service_path
    data_dir = _get_data_dir()
    if _auth_service is None or _auth_service_path != data_dir:
        from src.services.auth_service import AuthService

        _auth_service = AuthService(data_dir / "auth_accounts.db")
        _auth_service_path = data_dir
    return _auth_service


def get_captcha_service():
    global _captcha_service, _captcha_service_path
    data_dir = _get_data_dir()
    if _captcha_service is None or _captcha_service_path != data_dir:
        from src.services.captcha_service import CaptchaService

        _captcha_service = CaptchaService(data_dir / "auth_accounts.db")
        _captcha_service_path = data_dir
    return _captcha_service


def migrate_legacy_admin():
    """Import the old password once; an existing account is never overwritten."""
    if not _load_credential_from_file():
        return get_auth_service().list_users()[0] if get_auth_service().list_users() else None
    return get_auth_service().import_superadmin(
        "admin", _password_hash_salt.hex(), _password_hash_stored.hex()
    )


def authenticate_user(username: str, password: str):
    return get_auth_service().authenticate(username, password)


def create_user_session(user_id: str) -> str:
    hours = int(os.getenv("ADMIN_SESSION_MAX_AGE_HOURS", str(SESSION_MAX_AGE_HOURS_DEFAULT)))
    return get_auth_service().create_session(user_id, ttl_hours=hours).token


def get_current_user(token: str):
    """Resolve a cookie to a live user; old identity-less tokens fail closed."""
    return get_auth_service().get_principal(token)


def verify_session(value: str) -> bool:
    """Compatibility wrapper for callers that only need an authentication check."""
    return get_current_user(value) is not None


def revoke_user_session(token: str) -> None:
    get_auth_service().revoke_session(token)


def verify_stored_password(password: str) -> bool:
    """Verify password against stored credential even when auth is disabled."""
    if not has_stored_password():
        return False
    return _verify_password_hash(password, _password_hash_salt, _password_hash_stored)


def is_password_set() -> bool:
    """Return whether initial password has been set (credential file exists and valid)."""
    if not is_auth_enabled():
        return False
    return has_stored_password()


def is_password_changeable() -> bool:
    """Return whether password can be changed via web/CLI (always True when auth enabled)."""
    return is_auth_enabled()


def _get_session_secret() -> Optional[bytes]:
    """Return session signing secret."""
    if not is_auth_enabled():
        return None
    return _load_session_secret()


def _validate_password(pwd: str) -> Optional[str]:
    """Return error message if invalid, None if valid."""
    if not pwd or not pwd.strip():
        return "密码不能为空"
    if len(pwd) < MIN_PASSWORD_LEN:
        return f"密码至少 {MIN_PASSWORD_LEN} 位"
    return None


def set_initial_password(password: str) -> Optional[str]:
    """
    Set initial password (first-time setup). Returns error message or None on success.
    Atomic write with 0o600 permissions.
    """
    err = _validate_password(password)
    if err:
        return err

    data_dir = _get_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    cred_path = _get_credential_path()

    salt = secrets.token_bytes(32)
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
    )
    salt_b64 = base64.standard_b64encode(salt).decode("ascii")
    hash_b64 = base64.standard_b64encode(derived).decode("ascii")
    content = f"{salt_b64}:{hash_b64}"

    try:
        tmp_path = cred_path.with_suffix(".tmp")
        tmp_path.write_text(content)
        tmp_path.chmod(0o600)
        tmp_path.replace(cred_path)
        _load_credential_from_file()
        # Preserve the legacy file for rollback, then establish the sole
        # superadmin in the account store used by all new authentication.
        migrate_legacy_admin()
        return None
    except OSError as e:
        logger.error("Failed to write credential file: %s", e)
        return "密码保存失败"


def verify_password(password: str) -> bool:
    """Verify password against stored credential. Constant-time where applicable."""
    if not is_auth_enabled():
        return True
    admin = next((user for user in get_auth_service().list_users() if user.role == "superadmin"), None)
    if admin is None:
        return verify_stored_password(password)
    return authenticate_user(admin.username, password) is not None


def change_password(current: str, new: str) -> Optional[str]:
    """
    Change password. Verifies current, writes new hash. Returns error message or None on success.
    """
    if not is_auth_enabled():
        return "认证功能未启用"
    if not is_password_set():
        return "尚未设置密码"

    admin = next((user for user in get_auth_service().list_users() if user.role == "superadmin"), None)
    if admin is None:
        return "尚未设置密码"
    try:
        get_auth_service().change_password(admin.id, current, new)
        return None
    except Exception as exc:
        return str(exc)


def create_session() -> str:
    """Backward-compatible administrator session for CLI/legacy test callers."""
    admins = [user for user in get_auth_service().list_users() if user.role == "superadmin"]
    if not admins:
        admin = migrate_legacy_admin()
        if admin is None:
            return ""
        admins = [admin]
    return create_user_session(admins[0].id)


def verify_session(value: str) -> bool:
    """Validate a revocable, user-bound opaque session token."""
    return get_current_user(value) is not None


def get_client_ip(request) -> str:
    """Get client IP, respecting TRUST_X_FORWARDED_FOR.

    When behind a single trusted reverse proxy, the proxy appends the real
    client IP as the rightmost entry in X-Forwarded-For.  We use [-1] instead
    of [0] so that an attacker cannot spoof an arbitrary leftmost value to
    rotate rate-limit buckets and bypass brute-force protection.
    """
    if os.getenv("TRUST_X_FORWARDED_FOR", "false").lower() == "true":
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[-1].strip()
    if request.client:
        return request.client.host or "127.0.0.1"
    return "127.0.0.1"


def check_rate_limit(ip: str) -> bool:
    """Return True if under limit, False if rate limited."""
    lock = _get_lock()
    now = time.time()
    with lock:
        expired_keys = [k for k, (_, ts) in _rate_limit.items() if now - ts > RATE_LIMIT_WINDOW_SEC]
        for k in expired_keys:
            del _rate_limit[k]
        if ip in _rate_limit:
            count, first_ts = _rate_limit[ip]
            if count >= RATE_LIMIT_MAX_FAILURES:
                return False
        return True


def record_login_failure(ip: str) -> None:
    """Record a failed login attempt for rate limiting."""
    lock = _get_lock()
    now = time.time()
    with lock:
        if ip in _rate_limit:
            count, first_ts = _rate_limit[ip]
            if now - first_ts > RATE_LIMIT_WINDOW_SEC:
                _rate_limit[ip] = (1, now)
            else:
                _rate_limit[ip] = (count + 1, first_ts)
        else:
            _rate_limit[ip] = (1, now)


def clear_rate_limit(ip: str) -> None:
    """Clear rate limit for IP after successful login."""
    lock = _get_lock()
    with lock:
        _rate_limit.pop(ip, None)


def overwrite_password(new_password: str) -> Optional[str]:
    """CLI-only reset for the sole superadmin; web users use admin management."""
    if not is_auth_enabled():
        return "认证功能未启用"
    if len(new_password or "") < MIN_PASSWORD_LEN:
        return f"密码至少 {MIN_PASSWORD_LEN} 位"
    try:
        admins = [user for user in get_auth_service().list_users() if user.role == "superadmin"]
        if not admins:
            get_auth_service().ensure_superadmin("admin", new_password)
        else:
            get_auth_service().reset_password(admins[0].id, admins[0].id, new_password)
        return None
    except Exception as exc:
        logger.error("Failed to reset superadmin password: %s", type(exc).__name__)
        return "密码保存失败"


def reset_password_cli() -> int:
    """Interactive CLI to reset password. Returns exit code."""
    _ensure_env_loaded()
    if not _is_auth_enabled_from_env():
        print("Error: Auth is not enabled. Set ADMIN_AUTH_ENABLED=true in .env", file=sys.stderr)
        return 1

    print("Enter new admin password (will not echo):", end=" ")
    pwd = getpass.getpass("")
    err = _validate_password(pwd)
    if err:
        print(f"Error: {err}", file=sys.stderr)
        return 1

    print("Confirm new password:", end=" ")
    pwd2 = getpass.getpass("")
    if pwd != pwd2:
        print("Error: Passwords do not match", file=sys.stderr)
        return 1

    err = overwrite_password(pwd)
    if err:
        print(f"Error: {err}", file=sys.stderr)
        return 1

    print("Password has been reset successfully.")
    return 0


def _main() -> int:
    """CLI entry: reset_password subcommand."""
    if len(sys.argv) > 1 and sys.argv[1] == "reset_password":
        return reset_password_cli()
    print("Usage: python -m src.auth reset_password", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(_main())

# -*- coding: utf-8 -*-
"""Password policy and hashing (Argon2id with legacy PBKDF2 verification)."""
from __future__ import annotations

import hashlib
import hmac

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 256
# Legacy hashes (no "$argon2" prefix) are PBKDF2-HMAC-SHA256 with this iteration count.
LEGACY_PBKDF2_ITERATIONS = 100_000

try:  # pragma: no cover - exercised implicitly
    from argon2 import PasswordHasher
    from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

    _ARGON2 = PasswordHasher()  # Argon2id, RFC 9106 low-memory profile (argon2-cffi defaults)
except Exception:  # pragma: no cover - fallback when argon2-cffi is unavailable
    PasswordHasher = None  # type: ignore[assignment]
    _ARGON2 = None


def validate_password(password: str) -> str | None:
    """Return an error message for an invalid password, or None when valid."""
    if not password or not password.strip():
        return "密码不能为空"
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"密码至少 {MIN_PASSWORD_LENGTH} 位"
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"密码不能超过 {MAX_PASSWORD_LENGTH} 位"
    return None


def hash_password(password: str) -> str:
    """Hash a password with Argon2id (or PBKDF2 600k when argon2 is unavailable)."""
    if _ARGON2 is not None:
        return _ARGON2.hash(password)
    import secrets

    salt = secrets.token_bytes(32)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600_000)
    return f"pbkdf2_sha256$600000${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str, legacy_salt_hex: str = "") -> tuple[bool, bool]:
    """Verify ``password`` against ``stored_hash``.

    Returns ``(ok, needs_rehash)``. Legacy bare-hex PBKDF2 hashes still verify
    and report ``needs_rehash=True`` so callers can transparently upgrade them.
    """
    if not stored_hash:
        return False, False
    if stored_hash.startswith("$argon2") and _ARGON2 is not None:
        try:
            return _ARGON2.verify(stored_hash, password), _ARGON2.check_needs_rehash(stored_hash)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False, False
    if stored_hash.startswith("pbkdf2_sha256$"):
        try:
            _, iterations, salt_hex, hash_hex = stored_hash.split("$", 3)
            salt = bytes.fromhex(salt_hex)
            expected = bytes.fromhex(hash_hex)
            derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
            return hmac.compare_digest(derived, expected), _ARGON2 is not None
        except (ValueError, TypeError):
            return False, False
    if legacy_salt_hex:
        try:
            salt = bytes.fromhex(legacy_salt_hex)
            derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, LEGACY_PBKDF2_ITERATIONS)
            expected = bytes.fromhex(stored_hash)
            return hmac.compare_digest(derived, expected), True
        except (ValueError, TypeError):
            return False, False
    return False, False

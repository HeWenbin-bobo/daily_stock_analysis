# -*- coding: utf-8 -*-
"""Server-generated, single-use human verification challenges."""
from __future__ import annotations

from contextlib import closing, contextmanager
import base64
import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from html import escape
from pathlib import Path


class CaptchaError(ValueError):
    """Challenge is invalid, expired, already used or for another action."""


@dataclass(frozen=True)
class CaptchaChallenge:
    id: str
    image: str
    expires_in: int


class CaptchaService:
    """Small local SVG CAPTCHA; no external provider or answer-bearing token."""

    TTL_SECONDS = 300

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._connect() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS captcha_challenges (
                    id TEXT PRIMARY KEY,
                    answer_hash TEXT NOT NULL,
                    action TEXT NOT NULL,
                    expires_at INTEGER NOT NULL,
                    consumed_at INTEGER
                )"""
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
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def issue(self, action: str) -> CaptchaChallenge:
        if action not in ("login", "create_user"):
            raise ValueError("unsupported captcha action")
        challenge_id = secrets.token_urlsafe(24)
        # Unambiguous glyphs keep this accessible without a speech provider.
        answer = "".join(secrets.choice("23456789ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(5))
        now = int(time.time())
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM captcha_challenges WHERE expires_at < ?", (now - 3600,))
            conn.execute(
                "INSERT INTO captcha_challenges VALUES (?, ?, ?, ?, NULL)",
                (challenge_id, self._answer_hash(answer), action, now + self.TTL_SECONDS),
            )
        letters = "".join(
            f'<text x="{24 + index * 30}" y="48" transform="rotate({(-8 + index * 4) % 16 - 8} {24 + index * 30} 48)" '
            f'font-size="30" font-family="monospace" font-weight="700" fill="hsl({190 + index * 18} 70% 38%)">{escape(char)}</text>'
            for index, char in enumerate(answer)
        )
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="190" height="64" viewBox="0 0 190 64" role="img" aria-label="人机校验图片">'
            '<rect width="190" height="64" rx="10" fill="#eef5fb"/>'
            '<path d="M0 20 Q50 0 95 28 T190 22 M0 50 Q55 26 110 50 T190 42" stroke="#9bb7ce" fill="none"/>'
            f'{letters}</svg>'
        )
        encoded = base64.b64encode(svg.encode()).decode("ascii")
        return CaptchaChallenge(challenge_id, f"data:image/svg+xml;base64,{encoded}", self.TTL_SECONDS)

    @staticmethod
    def _answer_hash(answer: str) -> str:
        return hashlib.sha256(answer.strip().upper().encode()).hexdigest()

    def issue_for_test(self, action: str, answer: str) -> CaptchaChallenge:
        """Create a known-answer challenge in tests without exposing it via HTTP."""
        if len(answer) != 5:
            raise ValueError("test answer must have five characters")
        challenge_id = secrets.token_urlsafe(24)
        now = int(time.time())
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO captcha_challenges VALUES (?, ?, ?, ?, NULL)",
                (challenge_id, self._answer_hash(answer), action, now + self.TTL_SECONDS),
            )
        return CaptchaChallenge(challenge_id, "data:image/svg+xml;base64,dGVzdA==", self.TTL_SECONDS)

    def verify(self, challenge_id: str, answer: str, action: str) -> None:
        if not challenge_id or not answer:
            raise CaptchaError("请输入验证码")
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM captcha_challenges WHERE id = ?", (challenge_id,)).fetchone()
            if row is None or row["consumed_at"] is not None:
                raise CaptchaError("验证码已失效，请刷新")
            now = int(time.time())
            conn.execute("UPDATE captcha_challenges SET consumed_at = ? WHERE id = ?", (now, challenge_id))
            # Consume attempts even when the answer is wrong; otherwise a caller
            # can brute-force one challenge indefinitely through implicit rollback.
            conn.commit()
            if row["expires_at"] < now:
                raise CaptchaError("验证码已过期，请刷新")
            if row["action"] != action:
                raise CaptchaError("验证码用途不匹配，请刷新")
            if not hmac.compare_digest(row["answer_hash"], self._answer_hash(answer)):
                raise CaptchaError("验证码不正确，请刷新")

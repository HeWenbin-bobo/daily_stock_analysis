# -*- coding: utf-8 -*-
"""Server-generated, single-use human verification challenges."""
from __future__ import annotations

from contextlib import contextmanager
import base64
import hashlib
import hmac
import io
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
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
        try:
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
        except sqlite3.OperationalError as exc:
            # The extended app shares a read-only auth volume; only the main
            # app issues/verifies captchas, so schema setup is best effort.
            if "readonly" not in str(exc).lower() and "read-only" not in str(exc).lower():
                raise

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
        return CaptchaChallenge(challenge_id, self._render_png(answer), self.TTL_SECONDS)

    @staticmethod
    def _render_png(answer: str) -> str:
        """Rasterise the glyphs; never return markup that spells the answer.

        An SVG built from ``<text>`` nodes looks like an image to the browser
        but is a plain string to any script that reads the data URI back, so
        the challenge could be solved without looking at it. Rendering to PNG
        makes the answer reachable only by reading pixels.
        """
        from PIL import Image, ImageDraw, ImageFont

        width, height = 190, 64
        image = Image.new("RGB", (width, height), "#eef5fb")
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default(size=30)
        for index, char in enumerate(answer):
            # Per-glyph colour and vertical offset break simple template matching.
            draw.text(
                (18 + index * 32, 12 + (index * 5) % 11),
                char,
                font=font,
                fill=(20 + index * 34 % 120, 60 + index * 21 % 90, 110),
                stroke_width=1,
            )
        for offset in range(0, width, 37):
            draw.line((offset, 0, offset - 28, height), fill="#9bb7ce", width=1)
            draw.line((offset, height - 1, offset + 34, 0), fill="#b9cfdf", width=1)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", optimize=True)
        return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")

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
        return CaptchaChallenge(challenge_id, "data:image/png;base64,dGVzdA==", self.TTL_SECONDS)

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

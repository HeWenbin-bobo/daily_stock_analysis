"""Single-use, expiring and action-bound human verification challenges."""
import base64
from pathlib import Path

import pytest

from src.services.captcha_service import CaptchaError, CaptchaService


@pytest.fixture()
def captcha(tmp_path: Path) -> CaptchaService:
    return CaptchaService(tmp_path / "accounts.db")


def test_challenge_is_image_not_an_answer_disclosure(captcha):
    challenge = captcha.issue_for_test("login", "A2B3C")
    assert challenge.id
    assert challenge.image.startswith("data:image/png;base64,")
    assert "answer" not in challenge.image.lower()
    assert challenge.expires_in == 300


def test_issued_challenge_does_not_carry_the_answer_in_extractable_text(captcha):
    """A real challenge must be an image, not markup a script can read back.

    The previous SVG renderer put every glyph in a ``<text>`` node, so a
    three-line regex recovered the answer with 100% accuracy -- the human
    check offered no protection at all. Decode whatever the service returns
    and assert the answer string is not recoverable from it.
    """
    challenge = captcha.issue("login")
    payload = challenge.image.split(",", 1)[1]
    raw = base64.b64decode(payload)
    assert b"<text" not in raw.lower()
    assert b"<svg" not in raw.lower()
    # PNG magic: the payload is rasterised, not a text document.
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")


def test_correct_answer_is_single_use_and_action_bound(captcha):
    challenge = captcha.issue_for_test("login", "A2B3C")
    captcha.verify(challenge.id, "A2B3C", "login")
    with pytest.raises(CaptchaError, match="失效"):
        captcha.verify(challenge.id, "A2B3C", "login")
    other = captcha.issue_for_test("login", "A2B3C")
    with pytest.raises(CaptchaError, match="不匹配"):
        captcha.verify(other.id, "A2B3C", "create_user")


def test_wrong_answer_cannot_be_replayed(captcha):
    challenge = captcha.issue_for_test("login", "A2B3C")
    with pytest.raises(CaptchaError, match="不正确"):
        captcha.verify(challenge.id, "definitely-wrong", "login")
    with pytest.raises(CaptchaError, match="失效"):
        captcha.verify(challenge.id, "A2B3C", "login")


def test_expired_challenge_is_rejected(captcha, monkeypatch):
    challenge = captcha.issue_for_test("login", "A2B3C")
    answer = "A2B3C"
    monkeypatch.setattr("src.services.captcha_service.time.time", lambda: 2_000_000_000)
    with pytest.raises(CaptchaError, match="过期"):
        captcha.verify(challenge.id, answer, "login")


def test_challenges_are_random(captcha):
    assert captcha.issue_for_test("login", "A2B3C").id != captcha.issue_for_test("login", "A2B3C").id

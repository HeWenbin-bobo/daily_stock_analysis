"""Single-use, expiring and action-bound human verification challenges."""
from pathlib import Path

import pytest

from src.services.captcha_service import CaptchaError, CaptchaService


@pytest.fixture()
def captcha(tmp_path: Path) -> CaptchaService:
    return CaptchaService(tmp_path / "accounts.db")


def test_challenge_is_image_not_an_answer_disclosure(captcha):
    challenge = captcha.issue_for_test("login", "A2B3C")
    assert challenge.id
    assert challenge.image.startswith("data:image/svg+xml;base64,")
    assert "answer" not in challenge.image.lower()
    assert challenge.expires_in == 300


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

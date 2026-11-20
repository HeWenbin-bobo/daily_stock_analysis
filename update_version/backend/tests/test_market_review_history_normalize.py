# -*- coding: utf-8 -*-
"""Stored reviews written before the degraded-scoring fix must not keep lying.

History is a snapshot: ``market_reviews.summary`` is a string persisted at
generation time. Rows created before the fix still say
``弱势｜30.0/100｜上涨 0 / 下跌 0`` for days whose breadth was never fetched.
The UI renders that string verbatim, so the false verdict survives forever
unless the read path normalises it.

Normalisation is display-only: the stored row is untouched (no migration, no
data rewrite), and reviews that genuinely had data are returned unchanged.

Run: ``python -m pytest update_version/backend/tests/test_market_review_history_normalize.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

from api import endpoints_hot as hot


def _degraded_row() -> dict:
    return {
        "review_date": "2026-11-14",
        "status": "degraded",
        "summary": "弱势｜30.0/100｜上涨 0 / 下跌 0",
        "breadth": {"advance": 0, "decline": 0, "total": 0, "advance_ratio": 0.0},
        "signals": {"score": 30.0, "tag": "弱势", "advice": "防守为主"},
    }


def _ok_row() -> dict:
    return {
        "review_date": "2026-11-11",
        "status": "ok",
        "summary": "偏暖｜89.7/100｜上涨 3232 / 下跌 1581",
        "breadth": {"advance": 3232, "decline": 1581, "total": 4813, "advance_ratio": 67.1},
        "signals": {"score": 89.7, "tag": "偏暖", "advice": "可进攻"},
    }


def test_degraded_history_summary_is_rewritten_for_display():
    out = hot._normalize_stored_review(_degraded_row())
    assert "30.0/100" not in out["summary"], out["summary"]
    assert "数据不足" in out["summary"]


def test_degraded_history_signals_lose_the_fake_score():
    out = hot._normalize_stored_review(_degraded_row())
    assert out["signals"]["available"] is False
    assert out["signals"]["score"] is None
    assert out["signals"]["tag"] == "数据不足"


def test_healthy_history_is_untouched():
    row = _ok_row()
    out = hot._normalize_stored_review(row)
    assert out["summary"] == row["summary"]
    assert out["signals"] == row["signals"]


def test_row_without_breadth_key_is_untouched():
    """历史行可能没有 breadth 字段（旧 schema）；不能因为缺字段就改写它。"""
    row = {"review_date": "2026-11-01", "status": "ok", "summary": "温和｜60/100｜上涨 100 / 下跌 90"}
    out = hot._normalize_stored_review(row)
    assert out["summary"] == row["summary"]


def test_normalizer_is_idempotent():
    once = hot._normalize_stored_review(_degraded_row())
    twice = hot._normalize_stored_review(once)
    assert once["summary"] == twice["summary"]

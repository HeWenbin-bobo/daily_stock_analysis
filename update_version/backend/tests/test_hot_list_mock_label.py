# -*- coding: utf-8 -*-
"""行情降级成 mock 时，不能把「模拟{code}」当成真实股票名返回。

`_mock_quote()` 的 name 是 ``f"模拟{code}"``、并且带 ``source: "mock"``，
但 ``get_daily_hot_list`` 直接 ``d["name"] = q.get("name")``，于是社区热榜
把合成名称渲染成真名，前端也看不出这一行是假的（实测页面上出现
「模拟300530」「模拟300824」）。行情缺失时应保留空名称并标出 mock，
而不是把占位符当真数据。

Run: ``python -m pytest update_version/backend/tests/test_hot_list_mock_label.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

from modules import community as cm


class _FakeConn:
    def __init__(self, rows):
        self._rows = rows

    def cursor(self):
        return self

    def execute(self, *a, **k):
        return self

    def fetchall(self):
        return self._rows

    def close(self):
        pass


def _row(symbol: str) -> dict:
    return {"symbol": symbol, "rank": 1, "score": 10.0,
            "change_pct": 1.0, "mention_count": 50, "rank_date": "2026-11-16"}


def test_mock_quote_name_is_not_presented_as_real(monkeypatch):
    monkeypatch.setattr(cm, "get_conn", lambda: _FakeConn([_row("300530")]))
    monkeypatch.setattr(
        cm, "fetch_quotes_bulk",
        lambda symbols, **kw: {"300530": {"name": "模拟300530", "price": 12.3, "source": "mock"}},
    )
    out = cm.get_daily_hot_list("2026-11-16", limit=10)
    # 不要求 name 为空串：契约是「不要出现假冒的真名」
    assert not out[0].get("name"), f"mock 名称不应作为真名返回: {out[0]!r}"
    assert "模拟" not in str(out[0].get("name", "")), out[0]
    assert out[0].get("is_mock") is True, out[0]


def test_real_quote_name_passes_through(monkeypatch):
    monkeypatch.setattr(cm, "get_conn", lambda: _FakeConn([_row("600519")]))
    monkeypatch.setattr(
        cm, "fetch_quotes_bulk",
        lambda symbols, **kw: {"600519": {"name": "贵州茅台", "price": 1442.1}},
    )
    out = cm.get_daily_hot_list("2026-11-16", limit=10)
    assert out[0]["name"] == "贵州茅台"
    assert not out[0].get("is_mock")


def test_missing_quote_leaves_no_fake_name(monkeypatch):
    monkeypatch.setattr(cm, "get_conn", lambda: _FakeConn([_row("000001")]))
    monkeypatch.setattr(cm, "fetch_quotes_bulk", lambda symbols, **kw: {})
    out = cm.get_daily_hot_list("2026-11-16", limit=10)
    assert not out[0].get("name"), out[0]

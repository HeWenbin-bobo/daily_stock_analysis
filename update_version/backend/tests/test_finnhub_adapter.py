# -*- coding: utf-8 -*-
"""Finnhub adapter for US-market K-lines in update_version.

Ported from ``stock_analysis/v1/backend/services/us_alternate_fetchers.py`` so
that the v1 project can be retired without losing a capability that has no
equivalent anywhere else in this repo (the main project ships AlphaVantage but
not Finnhub).

Contract:
  * no ``FINNHUB_API_KEY`` -> adapter silently reports unavailable (never raises)
  * only daily bars, only US symbols
  * a failure in Finnhub must fall through to the next source, not abort the chain
  * A-share / HK behaviour is unchanged

Run: ``python -m pytest update_version/backend/tests/test_finnhub_adapter.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

from core import data_source as ds


class FakeResponse:
    def __init__(self, payload, status: int = 200):
        self._payload = payload
        self.status_code = status

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    """Keep the suite fast; the real adapter sleeps to respect rate limits."""
    monkeypatch.setattr(ds.time, "sleep", lambda *_: None)


def test_missing_api_key_means_adapter_is_unavailable(monkeypatch):
    monkeypatch.delenv("FINNHUB_API_KEY", raising=False)
    adapter = ds.FinnhubAdapter()
    assert adapter.is_configured() is False
    assert adapter.fetch_kline("AAPL", period="daily", days=30) == []


def test_daily_us_bars_are_normalized(monkeypatch):
    monkeypatch.setenv("FINNHUB_API_KEY", "test-key")
    payload = {
        "s": "ok",
        "t": [1700000000, 1700086400],
        "o": [100.0, 101.0],
        "h": [102.0, 103.0],
        "l": [99.0, 100.0],
        "c": [101.0, 102.0],
        "v": [1000, 2000],
    }
    monkeypatch.setattr(ds, "_http_get_json", lambda *a, **kw: payload)

    bars = ds.FinnhubAdapter().fetch_kline("AAPL", period="daily", days=30)
    assert [b["close"] for b in bars] == [101.0, 102.0]
    assert [b["volume"] for b in bars] == [1000.0, 2000.0]
    assert bars[0]["date"].count("-") == 2  # YYYY-MM-DD
    assert bars[0]["high"] == 102.0


def test_non_daily_period_is_declined(monkeypatch):
    monkeypatch.setenv("FINNHUB_API_KEY", "test-key")
    calls = []
    monkeypatch.setattr(ds, "_http_get_json", lambda *a, **kw: calls.append(1))
    assert ds.FinnhubAdapter().fetch_kline("AAPL", period="weekly", days=30) == []
    assert calls == [], "非日线周期不应发起网络请求"


def test_ashare_codes_are_declined(monkeypatch):
    monkeypatch.setenv("FINNHUB_API_KEY", "test-key")
    calls = []
    monkeypatch.setattr(ds, "_http_get_json", lambda *a, **kw: calls.append(1))
    assert ds.FinnhubAdapter().fetch_kline("600519", period="daily", days=30) == []
    assert calls == []


def test_provider_failure_returns_empty_instead_of_raising(monkeypatch):
    monkeypatch.setenv("FINNHUB_API_KEY", "test-key")
    monkeypatch.setattr(ds, "_http_get_json", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("boom")))
    assert ds.FinnhubAdapter().fetch_kline("AAPL", period="daily", days=30) == []


def test_provider_no_data_status_is_treated_as_empty(monkeypatch):
    monkeypatch.setenv("FINNHUB_API_KEY", "test-key")
    monkeypatch.setattr(ds, "_http_get_json", lambda *a, **kw: {"s": "no_data"})
    assert ds.FinnhubAdapter().fetch_kline("AAPL", period="daily", days=30) == []


def test_us_codes_reach_finnhub_in_the_fallback_chain(monkeypatch):
    """The A-share plausibility guard must not swallow US symbols."""
    monkeypatch.setenv("FINNHUB_API_KEY", "test-key")
    seen = {}

    def fake_get(url, params=None, timeout=None):
        seen["symbol"] = params["symbol"]
        return {"s": "ok", "t": [1700000000], "o": [1.0], "h": [2.0],
                "l": [0.5], "c": [1.5], "v": [10]}

    monkeypatch.setattr(ds, "_http_get_json", fake_get)
    bars = ds.fetch_kline_with_fallback("AAPL", days=30)
    assert seen.get("symbol") == "AAPL"
    assert len(bars) == 1 and bars[0]["close"] == 1.5


def test_ashare_symbols_do_not_hit_finnhub(monkeypatch):
    monkeypatch.setenv("FINNHUB_API_KEY", "test-key")
    calls = []
    monkeypatch.setattr(ds, "_http_get_json", lambda *a, **kw: calls.append(1))
    # A 股由 akshare/baostock 负责；这里只断言 Finnhub 未被调用
    ds.fetch_kline_with_fallback("600519", days=30)
    assert calls == []


def test_us_weekly_kline_does_not_fabricate_data(monkeypatch):
    """周/月线 Finnhub 不支持；美股不能退化成 A 股形态的 mock 数据。"""
    monkeypatch.setenv("FINNHUB_API_KEY", "test-key")
    calls = []
    monkeypatch.setattr(ds, "_http_get_json", lambda *a, **kw: calls.append(1))
    bars = ds.fetch_kline_with_fallback("AAPL", period="weekly", days=60)
    assert bars == [], "美股非日线周期不应返回合成数据"
    assert calls == []


def test_us_symbol_recognizer():
    for code in ("AAPL", "brk.b", "TSLA"):
        assert ds._is_us_symbol(code) is True, code
    for code in ("600519", "00700", "hk00700", "", "1234567"):
        assert ds._is_us_symbol(code) is False, code


def test_unconfigured_finnhub_is_skipped_without_recording_failure(monkeypatch):
    """没配 key 是"未启用"，不是"故障"；不能把健康面板染红。"""
    monkeypatch.delenv("FINNHUB_API_KEY", raising=False)
    recorded = []
    adapter = ds.FinnhubAdapter()
    monkeypatch.setattr(adapter, "record_failure", lambda *a, **kw: recorded.append(a))

    class OkAkshare(ds.DataSourceAdapter):
        def __init__(self):
            super().__init__("akshare")

        def fetch_quote(self, code):
            return {"code": code, "price": 1.0}

        def fetch_kline(self, code, period="daily", days=120):
            return []  # 强制走完整条链

    monkeypatch.setattr(ds, "_get_adapter",
                        lambda name: OkAkshare() if name == "akshare"
                        else (adapter if name == "finnhub" else None))
    monkeypatch.setattr(ds, "_FALLBACK_ORDER", ["akshare", "finnhub"])
    ds.clear_cache()
    ds.fetch_kline_with_fallback("600519", days=30)
    assert recorded == [], f"未配置的 finnhub 被记为失败: {recorded}"

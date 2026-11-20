# -*- coding: utf-8 -*-
"""When every source is skipped, the caller must be able to say *why*.

Observed in the running container: 32 abandoned upstream calls filled the
ceiling, so akshare/baostock/finnhub were all skipped and the kline endpoint
silently returned synthetic data. The UI only said "sandbox environment", which
points the operator at the wrong thing — the real cause was the abandoned-call
ceiling, and the fix is to stop leaking threads (or retry), not to accept mock
data.

These tests pin the diagnostic surface:
  * ``last_source_error()`` reports the most recent per-source failure reason
  * ``fetch_kline_with_fallback`` still degrades to mock (fail-soft unchanged)
  * the mock payload carries the reason so endpoints can surface it

Run: ``python -m pytest update_version/backend/tests/test_datasource_degrade_reason.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

from core import data_source as ds


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    monkeypatch.setattr(ds, "_abandoned", [])
    monkeypatch.setattr(ds, "_FALLBACK_ORDER", ["akshare", "baostock"])
    ds.clear_cache()
    yield
    ds.clear_cache()


def _install_failing(monkeypatch, message: str = "upstream boom"):
    class Failing(ds.DataSourceAdapter):
        def __init__(self):
            super().__init__("akshare")

        def fetch_quote(self, code):
            raise RuntimeError(message)

        def fetch_kline(self, code, period="daily", days=120):
            raise RuntimeError(message)

    monkeypatch.setattr(ds, "_get_adapter", lambda name: Failing() if name == "akshare" else None)


def test_last_source_error_records_the_reason(monkeypatch):
    _install_failing(monkeypatch, "RemoteDisconnected")
    ds.fetch_kline_with_fallback("600519", days=30)
    reason = ds.last_source_error()
    # 安全契约：只记「源 + 类别」，不记原始异常文本（后者可能含带凭据的 URL）
    assert "akshare" in reason, reason
    assert "connection" in reason or "unknown" in reason, reason


def test_mock_kline_carries_the_degrade_reason(monkeypatch):
    _install_failing(monkeypatch, "ceiling reached")
    bars = ds.fetch_kline_with_fallback("600519", days=30)
    assert ds.is_mock_payload(bars) is True
    reason = getattr(bars, "degrade_reason", "")
    assert "akshare" in reason, f"mock 数据未带降级原因: {reason!r}"


def test_degrade_reason_cleared_after_a_real_success(monkeypatch):
    _install_failing(monkeypatch, "transient")
    ds.fetch_kline_with_fallback("600519", days=30)
    assert ds.last_source_error()

    class Good(ds.DataSourceAdapter):
        def __init__(self):
            super().__init__("akshare")

        def fetch_quote(self, code):
            return {"code": code, "price": 1.0}

        def fetch_kline(self, code, period="daily", days=120):
            return [{"date": "2026-01-01", "open": 1, "high": 1, "low": 1,
                     "close": 1, "volume": 1}]

    monkeypatch.setattr(ds, "_get_adapter", lambda name: Good() if name == "akshare" else None)
    ds.clear_cache()
    bars = ds.fetch_kline_with_fallback("600519", days=30)
    assert ds.is_mock_payload(bars) is False
    assert ds.last_source_error() == "", "成功之后仍残留旧的失败原因会误导排障"


def test_fail_soft_is_preserved(monkeypatch):
    """降级行为本身不能改变：取不到数据仍返回可用结构，绝不抛给调用方。"""
    _install_failing(monkeypatch, "down")
    bars = ds.fetch_kline_with_fallback("600519", days=30)
    assert isinstance(bars, list) and len(bars) > 0


def test_ceiling_skip_reason_is_reported(monkeypatch):
    """超过放弃线程上限时，错误原因必须能追溯到 ceiling，而不是笼统的超时。"""
    class Alive:
        def is_alive(self):
            return True

    monkeypatch.setattr(ds, "_abandoned", [Alive()] * ds._MAX_ABANDONED_THREADS)

    class Slow(ds.DataSourceAdapter):
        def __init__(self):
            super().__init__("akshare")

        def fetch_quote(self, code):
            raise AssertionError("不应真正调用上游")

        def fetch_kline(self, code, period="daily", days=120):
            raise AssertionError("不应真正调用上游")

    monkeypatch.setattr(ds, "_get_adapter", lambda name: Slow() if name == "akshare" else None)
    ds.fetch_kline_with_fallback("600519", days=30)
    reason = ds.last_source_error()
    # ceiling 被归类成固定枚举，避免把内部阈值细节透给调用方
    assert "ceiling" in reason, reason


def test_health_report_distinguishes_unconfigured_from_failing(monkeypatch):
    """「未配置」和「配置了但一直失败」是两种完全不同的处置。

    finnhub 在没有 FINNHUB_API_KEY 时失败计数一路涨到 225，健康面板显示
    「三个源全在失败」，运维会去查网络而不是查 key。健康表只存计数，配置态
    必须在报告里补出来，否则这个区别在任何接口上都看不见。
    """
    class Unconfigured(ds.DataSourceAdapter):
        def __init__(self):
            super().__init__("finnhub")

        def is_configured(self):
            return False

    class Configured(ds.DataSourceAdapter):
        def __init__(self):
            super().__init__("akshare")

        def is_configured(self):
            return True

    adapters = {"baostock": Unconfigured(), "akshare": Configured()}
    monkeypatch.setattr(ds, "_get_adapter", lambda name: adapters.get(name))

    report = ds.get_health_report()
    configured = {row["source_name"]: row["configured"] for row in report["sources"]}
    assert configured.get("baostock") is False, configured
    assert configured.get("akshare") is True, configured


def test_unconfigured_source_still_listed_before_any_call(monkeypatch):
    """刚部署时健康表是空的；配置态不能因此从面板上消失。"""
    class Unconfigured(ds.DataSourceAdapter):
        def __init__(self):
            super().__init__("baostock")

        def is_configured(self):
            return False

    monkeypatch.setattr(ds, "_get_adapter", lambda name: Unconfigured() if name == "baostock" else None)
    names = {row["source_name"] for row in ds.get_health_report()["sources"]}
    assert names == set(ds._FALLBACK_ORDER), names


def test_data_kline_endpoint_reports_mock_reason(monkeypatch):
    """`/api/v2/data/kline` 只给 is_mock 不给原因，等于让用户面对「合成数据」发呆。

    technical 端点早就带了 mock_reason，通用 data 端点漏了同一件事 —— 前端
    横幅是同一套组件，缺这个字段时只显示「展示的是合成数据」。
    """
    _install_failing(monkeypatch, "upstream down")
    from fastapi.testclient import TestClient
    from core import cron as cron_mod
    # 用 monkeypatch 关调度器：直接赋值会把 APS_AVAILABLE 永久留在 False，
    # 后面所有调度器测试都会因为「APScheduler not installed」失败（实测连带 8 个）。
    monkeypatch.setattr(cron_mod, "APS_AVAILABLE", False)
    from app import app

    client = TestClient(app)
    r = client.get("/api/v2/data/kline?code=000000&days=30")
    assert r.status_code == 200, r.text[:200]
    body = r.json()
    assert body.get("is_mock") is True, body
    assert body.get("mock_reason"), "is_mock 为真时必须给出降级原因"


def test_empty_result_adapters_produce_a_meaningful_reason(monkeypatch):
    """适配器对未知代码返回空列表时不抛异常，reason 会退化成 "no adapter available"。

    那会让看板显示成「没有任何数据源可用」——而实际是每个源都拒绝了这个代码。
    降级原因必须能区分「源挂了」与「这个代码没数据」。
    """
    class Empty(ds.DataSourceAdapter):
        def __init__(self, name):
            super().__init__(name)

        def is_configured(self):
            return True

        def fetch_quote(self, code):
            return None

        def fetch_kline(self, code, period="daily", days=120):
            return []

    monkeypatch.setattr(ds, "_get_adapter", lambda name: Empty(name))
    ds.clear_cache()
    bars = ds.fetch_kline_with_fallback("000000", days=30)
    assert ds.is_mock_payload(bars) is True
    reason = getattr(bars, "degrade_reason", "") or ds.last_source_error()
    assert "empty" in reason, reason
    assert "no adapter available" not in reason, reason

# -*- coding: utf-8 -*-
"""合成行情必须被标记出来，且降级原因要可读。

容器实测（干净镜像重建后）：数据源全部不可用时，`/data/quote?code=600519`
返回 `{"name": "模拟600519", "price": 22.47, "source": "mock"}` ——
茅台真实价格约 1457 元，22.47 是随机的合成价。

两个问题：
1. `market-data` 没有透传 `is_mock`，前端把它当真实报价渲染；
2. quote 路径**从不**调 `_record_source_error`，`/data/health` 的 `last_error`
   恒为空 —— 用户连「为什么是假数据」都查不到。

Run: ``python -m pytest update_version/backend/tests/test_mock_quote_is_labeled.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

from core import data_source as ds


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    """完全隔离：清缓存 + 重置降级原因 + 固定 fallback 链。

    只清缓存不够 —— 别的测试可能留下 `_FALLBACK_ORDER` 或适配器单例，
    导致 clear_cache 后仍命中旧数据（实测全量跑时 mock 泄漏进"成功"用例）。
    """
    monkeypatch.setattr(ds, "_abandoned", [])
    monkeypatch.setattr(ds, "_FALLBACK_ORDER", ["akshare"])
    monkeypatch.setattr(ds, "_ADAPTERS", {})
    ds.clear_cache()
    ds._clear_source_error()
    yield
    ds.clear_cache()
    ds._clear_source_error()


def _install_failing(monkeypatch, msg="upstream down"):
    class Bad(ds.DataSourceAdapter):
        def __init__(self):
            super().__init__("akshare")

        def fetch_quote(self, code):
            raise RuntimeError(msg)

    monkeypatch.setattr(ds, "_get_adapter", lambda name: Bad() if name == "akshare" else None)
    monkeypatch.setattr(ds, "_FALLBACK_ORDER", ["akshare"])


def test_mock_quote_carries_degrade_reason(monkeypatch):
    _install_failing(monkeypatch)
    q = ds.fetch_quote_with_fallback("600519")
    assert ds.is_mock_payload(q) is True, q
    assert q.get("degrade_reason"), "合成行情必须带降级原因"


def test_mock_quote_records_last_source_error(monkeypatch):
    _install_failing(monkeypatch)
    ds.fetch_quote_with_fallback("600519")
    reason = ds.last_source_error()
    assert reason, "全源失败后 last_source_error 不能为空"
    assert "akshare" in reason, reason


def test_success_clears_last_source_error(monkeypatch):
    """成功后必须清空降级原因。

    ★ 前置断言不可省：全量跑时本测试曾假失败 —— 拿到的 `q` 是 mock，
    说明 monkeypatch 的适配器没被用上（进程级状态被其它模块动过）。
    先断言适配器确实命中，失败原因才指向真正的契约而不是环境。
    """
    code = "300999"

    class Good(ds.DataSourceAdapter):
        def __init__(self):
            super().__init__("akshare")

        def is_available(self):
            # ★ 必须显式返回 True：基类的 is_available() 依赖健康计数，
            #   新实例初始为「不可用」，fallback 链会在调用 fetch_quote **之前**
            #   就跳过它（degrade_reason 会写 "akshare: unhealthy"）——
            #   这就是本测试在全量跑时假失败的真正原因。
            return True

        def fetch_quote(self, c):
            return {"code": c, "name": "测试股", "price": 10.0, "source": "akshare"}

    good = Good()
    # 对所有源都返回 good：`test_datasource_degrade_reason` 的 fixture 会把
    # `_FALLBACK_ORDER` 恢复成 ["akshare","baostock"]，只 patch akshare 的话
    # baostock 会返回 None → 继续走到 mock，测试就假失败了。
    monkeypatch.setattr(ds, "_get_adapter", lambda name: good)
    monkeypatch.setattr(ds, "_FALLBACK_ORDER", ["akshare"])
    ds.clear_cache()
    ds._record_source_error("previous: timeout")
    assert ds.last_source_error()

    q = ds.fetch_quote_with_fallback(code)
    assert ds.is_mock_payload(q) is False, f"适配器未被使用，拿到 {q}"

    # 再直接验证一次：适配器本身返回的是真数据
    direct = good.fetch_quote(code)
    assert ds.is_mock_payload(direct) is False
    assert ds.last_source_error() == ""


def test_market_data_response_marks_mock():
    """端点层要透传 is_mock，否则前端会把合成价当真。"""
    import inspect
    from api import endpoints_hot as hot
    src = inspect.getsource(hot.hot_analysis_market_data)
    assert '"is_mock"' in src or "'is_mock'" in src, "market-data 必须透传 is_mock"
    assert "mock_reason" in src, "应同时给出原因"

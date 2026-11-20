# -*- coding: utf-8 -*-
"""``/hot-analysis/market-data`` 必须走扩展自己的批量行情（带缓存）。

容器实测（修复前）：单只票每次 18~22 秒，**无缓存**，每次请求都重新拉。
前端 axios 超时 30s 只剩 8s 余量 —— 网络稍慢就超时降级成 "-"。
前端表现：自选股页「现价/涨跌幅」恒为 `-`。

修复后：首次 ≤8s（预算内），缓存命中 0.6~0.8s。

Run: ``python -m pytest update_version/backend/tests/test_market_data_uses_bulk_cache.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))


def _src() -> str:
    """延迟 import：收集阶段 conftest 还没调整 sys.path。"""
    import inspect
    from api import endpoints_hot as hot
    return inspect.getsource(hot.hot_analysis_market_data)


def _code_only(src: str) -> str:
    """去掉注释行，只留可执行代码（注释里会提到旧实现的名字）。"""
    return "\n".join(ln for ln in src.splitlines() if not ln.strip().startswith("#"))


def test_market_data_uses_bulk_fetch_not_main_serial_helper():
    src = _src()
    assert "fetch_quotes_bulk" in src, "应使用带缓存的批量行情"
    assert "_fetch_market_data" not in _code_only(src), (
        "不应再调主项目的串行无缓存实现（实测单票 18~22s）"
    )


def test_market_data_passes_a_budget():
    """必须带总预算，否则上游挂起时会占满请求线程。"""
    assert "budget_seconds" in _src()


def test_market_data_maps_quote_fields():
    """返回结构要能被前端 WatchlistView 直接消费。"""
    src = _src()
    for field in ('"price"', '"change_pct"', '"name"'):
        assert field in src, f"缺少字段映射 {field}"

# -*- coding: utf-8 -*-
"""降级到 baostock 时，行情里的股票名不能变成股票代码。

实测（容器内，akshare 不可用 → 回退 baostock）：

    GET /api/v2/data/quote?code=600519
    {"code":"600519","name":"600519", ...,"source":"baostock"}
    GET /api/v2/hot-analysis/market-data?codes=600519
    {"code":"sh600519","name":"贵州茅台", ...}

同一个界面里两处名称对不上：一处是「贵州茅台」，一处是「600519」。
baostock 本身不提供名称，旧实现直接把 code 填进 name —— 用户看到的是
一串数字，看起来像"没拿到数据"。

Run: ``python -m pytest update_version/backend/tests/test_quote_name_consistency.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

from core import data_source as ds


def test_baostock_quote_fills_name_from_resolver(monkeypatch):
    """名称应来自解析器，而不是把 code 填进去。"""
    adapter = ds.BaostockAdapter()

    class _RS:
        error_code = "0"
        def __init__(self):
            self._rows = [
                ["2026-11-16", "1400", "1450", "1390", "1440", "1000", "1000000"],
                ["2026-11-17", "1440", "1470", "1430", "1457.7", "2000", "2000000"],
            ]
            self._i = -1
        def next(self):
            self._i += 1
            return self._i < len(self._rows)
        def get_row_data(self):
            return self._rows[self._i]

    class _BS:
        def query_history_k_data_plus(self, *a, **k):
            return _RS()

    monkeypatch.setattr(adapter, "_ensure_bs", lambda: _BS())
    monkeypatch.setattr(adapter, "record_success", lambda: None)
    # 解析器给出名称
    monkeypatch.setattr(ds, "_lookup_stock_name", lambda code: "贵州茅台", raising=False)

    out = adapter.fetch_quote("600519")
    assert out is not None, "fetch_quote 不应失败"
    assert out["name"] == "贵州茅台", out
    assert out["name"] != "600519", "不能把 code 当名称"


def test_baostock_quote_without_resolver_leaves_name_empty(monkeypatch):
    """解析不到名称时留空，而不是伪装成名称。"""
    adapter = ds.BaostockAdapter()

    class _RS:
        error_code = "0"
        def __init__(self):
            self._rows = [
                ["2026-11-16", "1400", "1450", "1390", "1440", "1000", "1000000"],
                ["2026-11-17", "1440", "1470", "1430", "1457.7", "2000", "2000000"],
            ]
            self._i = -1
        def next(self):
            self._i += 1
            return self._i < len(self._rows)
        def get_row_data(self):
            return self._rows[self._i]

    class _BS:
        def query_history_k_data_plus(self, *a, **k):
            return _RS()

    monkeypatch.setattr(adapter, "_ensure_bs", lambda: _BS())
    monkeypatch.setattr(adapter, "record_success", lambda: None)
    monkeypatch.setattr(ds, "_lookup_stock_name", lambda code: None, raising=False)

    out = adapter.fetch_quote("600519")
    assert out is not None
    assert not out.get("name") or out["name"] != "600519", out


def test_lookup_handles_dataclass_return_value(monkeypatch):
    """真实解析器返回的是 dataclass，不是 dict。

    我最初按 dict 处理，`str(entry)` 得到的是整段 repr：
    ``"Stock(code='600519', name='贵州茅台', market='a')"`` ——
    单元测试里 monkeypatch 直接返回字符串，掩盖了这个错误，
    直到在容器里实测才暴露。
    """
    from dataclasses import dataclass

    @dataclass
    class Stock:
        code: str
        name: str
        market: str

    import importlib
    real = importlib.import_module

    def fake_import(name, *a, **k):
        if name == "src.services.name_to_code_resolver":
            mod = type("M", (), {"lookup_stock_by_code": staticmethod(lambda c: Stock(c, "贵州茅台", "a"))})()
            return mod
        return real(name, *a, **k)

    monkeypatch.setattr(importlib, "import_module", fake_import)
    assert ds._lookup_stock_name("600519") == "贵州茅台"


def test_lookup_returns_none_when_name_equals_code(monkeypatch):
    """解析器若只回了个 code 当名称，也算没查到。"""
    import importlib
    real = importlib.import_module

    class Stub:
        name = "600519"

    def fake_import(name, *a, **k):
        if name == "src.services.name_to_code_resolver":
            return type("M", (), {"lookup_stock_by_code": staticmethod(lambda c: Stub())})()
        return real(name, *a, **k)

    monkeypatch.setattr(importlib, "import_module", fake_import)
    assert ds._lookup_stock_name("600519") is None

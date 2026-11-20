# -*- coding: utf-8 -*-
"""Stock search endpoint (ported from stock_analysis/v1 ``GET /api/stocks/search``).

v1 shipped a code/name search over its own built-in name tables. update_version
only had a free-text code input, so the capability was missing. Rather than copy
v1's ~100-row tables, this reuses the main project's resolver
(``src.services.name_to_code_resolver``), which already covers A/HK/US plus
pinyin and fuzzy matching.

Run: ``python -m pytest update_version/backend/tests/test_technical_search.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest
from fastapi import HTTPException
from types import SimpleNamespace

from api import endpoints_technical as api


def _request(host: str = "127.0.0.1"):
    return SimpleNamespace(client=SimpleNamespace(host=host))


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    monkeypatch.setattr(api, "_require_rate_limit", lambda *a, **kw: None)


def _install_fake_resolver(monkeypatch, mapping):
    class FakeStock:
        def __init__(self, code, name, market):
            self.code, self.name, self.market = code, name, market

    monkeypatch.setattr(api, "_load_name_resolver", lambda: (
        lambda q: [FakeStock(c, n, m) for c, n, m in mapping if q.upper() in c.upper() or q in n],
        lambda code: next((FakeStock(c, n, m) for c, n, m in mapping if c == code.upper()), None),
    ), raising=True)
    # 前缀搜索会读主项目真实 stockDB；全量跑时它可能已被其他用例预热，
    # 这里统一置空，保证用例只依赖自己声明的 mapping。
    monkeypatch.setattr(api, "_iter_stock_db", lambda: iter([]))


def test_empty_query_returns_no_results():
    out = api.search_stocks(q="", request=_request())
    assert out == {"items": []}


def test_blank_query_is_rejected_or_empty():
    out = api.search_stocks(q="   ", request=_request())
    assert out["items"] == []


def test_code_prefix_matches(monkeypatch):
    _install_fake_resolver(monkeypatch, [("600519", "贵州茅台", "a"), ("600036", "招商银行", "a")])
    items = api.search_stocks(q="6005", request=_request())["items"]
    assert [i["code"] for i in items] == ["600519"]


def test_chinese_name_matches(monkeypatch):
    _install_fake_resolver(monkeypatch, [("600519", "贵州茅台", "a"), ("000858", "五粮液", "a")])
    items = api.search_stocks(q="茅台", request=_request())["items"]
    assert items[0]["code"] == "600519"
    assert items[0]["market"] == "a"


def test_results_are_capped(monkeypatch):
    _install_fake_resolver(monkeypatch, [(f"60{i:04d}", f"测试{i}", "a") for i in range(50)])
    items = api.search_stocks(q="6", request=_request())["items"]
    assert 0 < len(items) <= api.SEARCH_LIMIT


def test_query_length_is_bounded():
    with pytest.raises(HTTPException) as caught:
        api.search_stocks(q="x" * 200, request=_request())
    assert caught.value.status_code == 400


def test_code_prefix_is_supported(monkeypatch):
    """v1 支持 `6005` 这类代码前缀；主项目解析器只认完整代码，需在此补齐。"""
    _install_fake_resolver(monkeypatch, [("600519", "贵州茅台", "a"), ("600036", "招商银行", "a")])
    monkeypatch.setattr(api, "_iter_stock_db", lambda: iter(
        [("600519", "贵州茅台"), ("600036", "招商银行"), ("000858", "五粮液")]
    ))
    items = api.search_stocks(q="6005", request=_request())["items"]
    assert [i["code"] for i in items] == ["600519"]


def test_code_prefix_respects_limit(monkeypatch):
    _install_fake_resolver(monkeypatch, [])
    monkeypatch.setattr(api, "_iter_stock_db", lambda: iter(
        [(f"6005{i:02d}", f"测试{i}") for i in range(100)]
    ))
    items = api.search_stocks(q="6005", request=_request())["items"]
    assert 0 < len(items) <= api.SEARCH_LIMIT


def test_resolver_failure_degrades_to_empty(monkeypatch):
    def boom():
        raise RuntimeError("resolver unavailable")

    monkeypatch.setattr(api, "_load_name_resolver", boom)
    assert api.search_stocks(q="茅台", request=_request())["items"] == []

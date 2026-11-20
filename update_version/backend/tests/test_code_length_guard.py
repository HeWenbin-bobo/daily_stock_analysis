# -*- coding: utf-8 -*-
"""所有接受 ``code`` 的入口都必须有长度上限。

第一次只给 ``/data/kline`` 与 ``/data/quote`` 加了 ``max_length``，但技术端点的
三个入口（``/technical/indicators``、``/technical/peak-trough``、
``/technical/llm-insight``）是手写取值的，同样把任意长度字符串拼进上游 URL。
这个文件把「一族的入口」一次性钉住，避免下次只修被点名的那一处。

Run: ``python -m pytest update_version/backend/tests/test_code_length_guard.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest
from fastapi.testclient import TestClient

from app import app

LONG_CODE = "A" * 300


@pytest.fixture()
def client():
    return TestClient(app)


def test_indicators_rejects_oversized_code(client):
    r = client.get(f"/api/v2/technical/indicators?code={LONG_CODE}")
    assert r.status_code == 422, r.text[:200]


def test_peak_trough_rejects_oversized_code(client):
    r = client.post("/api/v2/technical/peak-trough", json={"code": LONG_CODE})
    assert r.status_code == 400, r.text[:200]
    assert "过长" in r.text or "32" in r.text, r.text[:200]


def test_llm_insight_rejects_oversized_code(client):
    r = client.post("/api/v2/technical/llm-insight", json={"code": LONG_CODE})
    assert r.status_code == 400, r.text[:200]


def test_kline_and_quote_still_guarded(client):
    """回归：这两个入口的上限不能因为共用校验而丢失。"""
    assert client.get(f"/api/v2/data/kline?code={LONG_CODE}").status_code == 422
    assert client.get(f"/api/v2/data/quote?code={LONG_CODE}").status_code == 422


@pytest.mark.parametrize("code", ["600519", "600519.SH", "hk00700", "AAPL"])
def test_normal_codes_still_pass_the_guard(client, code):
    """校验只挡超长，不误伤合法代码（长度范围内交给后续业务逻辑）。"""
    r = client.post("/api/v2/technical/peak-trough", json={"code": code})
    assert r.status_code != 400 or "过长" not in r.text, r.text[:200]


def test_market_data_rejects_oversized_codes(client):
    """market-data 只限了「数量 ≤50」，没限单个代码长度。

    50 个几千字符的"代码"同样能把巨量输入拼进上游请求。
    """
    r = client.get("/api/v2/hot-analysis/market-data?codes=" + "A" * 300)
    assert r.status_code in (400, 422), r.text[:200]


def test_market_data_rejects_oversized_single_code_in_list(client):
    r = client.get("/api/v2/hot-analysis/market-data?codes=600519," + "B" * 60)
    assert r.status_code == 400, r.text[:200]


def test_market_data_accepts_normal_list(client):
    r = client.get("/api/v2/hot-analysis/market-data?codes=600519,000858,AAPL")
    assert r.status_code != 400 or "过长" not in r.text, r.text[:200]

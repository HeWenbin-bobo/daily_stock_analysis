# -*- coding: utf-8 -*-
"""复盘详情/删除端点的非法日期必须返回 400，而不是 404。

`/market-review/{date}` 家族里，`/export` 与 `/pdf` 早就有 `_safe_review_date`
校验（非法 → 400），但**详情与删除端点漏了**：`abc` / `9999-99-99` 直接查库
查不到 → 404「复盘不存在」。

两者语义不同：400 = 你给的格式不对；404 = 那天确实没生成过。
用户看到 404 会以为「那天没跑」，实际是请求写错了。

Run: ``python -m pytest update_version/backend/tests/test_market_review_date_validation.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest
from fastapi.testclient import TestClient

from app import app

BAD_DATES = ["abc", "9999-99-99", "2026-13-01", "20261118", ""]


@pytest.fixture()
def client():
    return TestClient(app)


@pytest.mark.parametrize("bad", BAD_DATES)
def test_detail_rejects_bad_date_with_400(client, bad):
    r = client.get(f"/api/v2/hot-analysis/market-review/{bad}")
    # 空串会匹配到列表端点，跳过
    if bad == "":
        pytest.skip("空日期由路由层处理")
    assert r.status_code == 400, f"{bad!r} -> {r.status_code} {r.text[:120]}"


@pytest.mark.parametrize("bad", ["abc", "9999-99-99"])
def test_delete_rejects_bad_date_with_400(client, bad):
    r = client.delete(f"/api/v2/hot-analysis/market-review/{bad}")
    assert r.status_code == 400, f"{bad!r} -> {r.status_code} {r.text[:120]}"


def test_valid_date_still_404_when_missing(client):
    """格式合法但没数据 → 仍是 404（不能把两种情况混成一种）。"""
    r = client.get("/api/v2/hot-analysis/market-review/1999-01-01")
    assert r.status_code == 404, r.text[:120]

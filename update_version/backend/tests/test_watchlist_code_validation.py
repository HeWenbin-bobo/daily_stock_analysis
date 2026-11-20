# -*- coding: utf-8 -*-
"""自选股的 code 是外部输入，但此前只校验了「非空且是字符串」。

实测能存进 190 个 'x'，以及 `'; DROP TABLE x; --` —— 这两条来自一次 fuzz，
随后原样渲染到表格里，把「⭐ 自选」页撑成一行乱码。绑定参数挡住了真正的
SQL 注入，但超长/非法代码本身仍是应当被拒绝的输入：它会被后续行情请求、
报告、导出等路径继续消费。

Run: ``python -m pytest update_version/backend/tests/test_watchlist_code_validation.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest
from fastapi.testclient import TestClient

from app import app  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    # history 模块由 endpoints_hot 以文件路径方式加载，不是 backend.core 的成员；
    # 它把 _DB_PATH 当模块常量用，所以只能连变量一起换。
    from api import endpoints_hot as hot

    monkeypatch.setattr(hot.db_history, "_DB_PATH", tmp_path / "history.db")
    hot.db_history.init_db()
    return TestClient(app)


@pytest.mark.parametrize("bad", [
    "x" * 190,                       # 超长
    "'; DROP TABLE x; --",           # SQL 片段
    "600519'; --",
    "600519 OR 1=1",
    "",
    "   ",
])
def test_watchlist_rejects_malformed_code(client, bad):
    r = client.post("/api/v2/hot-analysis/watchlist", json={"code": bad})
    assert r.status_code == 400, f"{bad!r} -> {r.status_code} {r.text[:160]}"


@pytest.mark.parametrize("good", ["600519", "000001", "AAPL", "hk00700", "600519.SH"])
def test_watchlist_accepts_real_codes(client, good):
    r = client.post("/api/v2/hot-analysis/watchlist", json={"code": good})
    assert r.status_code == 200, f"{good!r} -> {r.status_code} {r.text[:160]}"


def test_watchlist_rejects_oversized_name_and_notes(client):
    assert client.post("/api/v2/hot-analysis/watchlist",
                       json={"code": "600519", "name": "名" * 200}).status_code == 400
    assert client.post("/api/v2/hot-analysis/watchlist",
                       json={"code": "600519", "notes": "备" * 1000}).status_code == 400

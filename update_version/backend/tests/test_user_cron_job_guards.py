# -*- coding: utf-8 -*-
"""用户定时任务：身份要认会话，任务数要有上限。

两个问题：

1. 端点读 ``request.state.user_id``（旧 ``X-User-Id`` 中间件写入），
   而多用户会话下身份在 ``request.state.current_user``。前端也不发那个 header，
   于是登录用户调用恒 401 —— 这条 API 实际上对谁都不可用。
2. 只有「限流 5 次/小时/IP」限制了**创建速度**，没有限制**总数**。
   用户可以攒出任意多个任务，全部指向 4 个重负载全局函数
   （大盘复盘 / 告警扫描 / 模拟盘结算 / 社区榜单），足以打垮服务。

Run: ``python -m pytest update_version/backend/tests/test_user_cron_job_guards.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest
from fastapi.testclient import TestClient

from app import app

MAX_JOBS = 20


def _req_with_session(uid: str):
    """构造一个带会话状态的 Request（中间件平时做的事）。"""
    from starlette.requests import Request

    scope = {"type": "http", "method": "POST", "path": "/api/v2/cron/user-jobs",
             "headers": [], "query_string": b""}
    req = Request(scope)
    req.state.current_user = _Principal(uid)
    req.state.user_id = uid
    return req


class _Principal:
    def __init__(self, uid: str):
        self.id = uid
        self.username = uid
        self.role = "user"


def test_endpoint_uses_session_identity(monkeypatch):
    """会话身份应被接受，不需要 X-User-Id 头。"""
    from api import endpoints_v2 as v2

    seen = {}

    class FakeCron:
        def add_user_job(self, **kw):
            seen.update(kw)
            return True

        def list_user_jobs(self, uid):
            return []

    monkeypatch.setattr(v2, "cron_mod", FakeCron())
    monkeypatch.setattr(v2, "audit", type("A", (), {"record": lambda *a, **k: None})())
    monkeypatch.setattr(v2, "_require_rate_limit", lambda *a, **k: None)

    out = v2.cron_user_jobs_add(
        {"job_id": "j1", "func_name": "run_alert_scan", "cron_expr": "0 * * * *"},
        _req_with_session("u1"),
    )
    assert out == {"job_id": "j1"}, out
    assert seen.get("user_id") == "u1", seen


def test_job_count_is_capped_per_user(monkeypatch):
    """超过上限必须拒绝，而不是无限增长。"""
    from api import endpoints_v2 as v2

    class FakeCron:
        def __init__(self):
            self.jobs = [{"job_id": f"j{i}"} for i in range(MAX_JOBS)]

        def add_user_job(self, **kw):
            return True

        def list_user_jobs(self, uid):
            return self.jobs

    monkeypatch.setattr(v2, "cron_mod", FakeCron())
    monkeypatch.setattr(v2, "audit", type("A", (), {"record": lambda *a, **k: None})())
    monkeypatch.setattr(v2, "_require_rate_limit", lambda *a, **k: None)

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as ei:
        v2.cron_user_jobs_add(
            {"job_id": "new", "func_name": "run_alert_scan", "cron_expr": "0 * * * *"},
            _req_with_session("u1"),
        )
    assert ei.value.status_code == 400
    assert "上限" in str(ei.value.detail) or str(MAX_JOBS) in str(ei.value.detail)

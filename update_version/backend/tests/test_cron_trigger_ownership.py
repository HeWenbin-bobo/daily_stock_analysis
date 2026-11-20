# -*- coding: utf-8 -*-
"""手动触发自定义定时任务必须校验归属 —— 已知他人 job_id 不得触发。

``POST /cron/trigger/{job_id}`` 此前无归属校验：job_id 是用户自定义字符串
（非随机 token），任何人猜到即可触发他人任务（消耗对方 LLM 额度 / 以其身份
产生分析）。修复后：有会话时 ``_check_resource_owner`` 只认会话身份。

Run: ``python -m pytest update_version/backend/tests/test_cron_trigger_ownership.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest
from fastapi import HTTPException
from starlette.requests import Request


class _Principal:
    def __init__(self, uid: str, role: str = "user"):
        self.id = uid
        self.username = uid
        self.role = role


def _req(uid: str, role: str = "user"):
    scope = {"type": "http", "method": "POST", "path": "/api/v2/cron/trigger/x",
             "headers": [], "query_string": b""}
    req = Request(scope)
    req.state.current_user = _Principal(uid, role)
    req.state.user_id = uid
    return req


def _fake_cron(jobs):
    class FakeCron:
        def list_user_jobs(self, *a, **k):
            return jobs

        def trigger_now(self, job_id):
            return True

    return FakeCron()


def _patch(v2, monkeypatch, jobs):
    monkeypatch.setattr(v2, "cron_mod", _fake_cron(jobs))
    monkeypatch.setattr(v2, "audit", type("A", (), {"record": lambda *a, **k: None})())
    monkeypatch.setattr(v2, "_require_rate_limit", lambda *a, **k: None)


def test_trigger_own_job_ok(monkeypatch):
    from api import endpoints_v2 as v2
    _patch(v2, monkeypatch, [{"job_id": "j1", "user_id": "alice"}])
    out = v2.cron_trigger("j1", _req("alice"))
    assert out == {"triggered": "j1"}, out


def test_trigger_others_job_forbidden(monkeypatch):
    from api import endpoints_v2 as v2
    _patch(v2, monkeypatch, [{"job_id": "j1", "user_id": "alice"}])
    with pytest.raises(HTTPException) as ei:
        v2.cron_trigger("j1", _req("bob"))
    assert ei.value.status_code == 403, ei.value.status_code


def test_trigger_unknown_job_404(monkeypatch):
    from api import endpoints_v2 as v2
    _patch(v2, monkeypatch, [{"job_id": "j1", "user_id": "alice"}])
    with pytest.raises(HTTPException) as ei:
        v2.cron_trigger("nope", _req("alice"))
    assert ei.value.status_code == 404


def test_trigger_superadmin_may_cross_user(monkeypatch):
    from api import endpoints_v2 as v2
    _patch(v2, monkeypatch, [{"job_id": "j1", "user_id": "alice"}])
    out = v2.cron_trigger("j1", _req("admin", role="superadmin"))
    assert out == {"triggered": "j1"}, out

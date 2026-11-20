# -*- coding: utf-8 -*-
"""Round 18：再平衡建议的 user_id 必须按会话收窄，不能裸读 query。

`POST /portfolio/rebalance` 的 `user_id` 此前直接来自 query 参数、无任何归属校验——
``GET /portfolio/rebalance?user_id=bob`` 即可读 bob 的全部持仓与市值
（每只票的成本、权重、行业分布）。修复：``_read_scope_user_id``，有会话只认会话身份，
查他人 403（超管除外）。

Run: ``python -m pytest update_version/backend/tests/test_rebalance_scope.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from api import endpoints_v2 as v2


class _Principal:
    def __init__(self, uid: str, role: str = "user"):
        self.id = uid
        self.username = uid
        self.role = role


def _req(uid: str, role: str = "user"):
    scope = {"type": "http", "method": "POST", "path": "/api/v2/portfolio/rebalance",
             "headers": [], "query_string": b""}
    req = Request(scope)
    req.state.current_user = _Principal(uid, role)
    req.state.user_id = uid
    return req


def _patch(v2mod, monkeypatch):
    monkeypatch.setattr(v2mod, "_require_rate_limit", lambda *a, **k: None)
    captured = {}
    def fake_rebalance(uid, *a, **k):
        captured["user_id"] = uid
        return {"actions": [], "note": "ok"}
    monkeypatch.setattr(v2mod.pf, "suggest_rebalance", fake_rebalance)
    return captured


def test_rebalance_own_scopes_to_self(monkeypatch):
    captured = _patch(v2, monkeypatch)
    out = v2.portfolio_rebalance(user_id="alice", request=_req("alice"))
    assert captured["user_id"] == "alice"
    assert out["note"] == "ok"


def test_rebalance_defaults_to_caller_when_no_query(monkeypatch):
    """不传 user_id → 默认本人（不传过滤就读自己，不读全表）。"""
    captured = _patch(v2, monkeypatch)
    v2.portfolio_rebalance(user_id=None, request=_req("alice"))
    assert captured["user_id"] == "alice"


def test_rebalance_other_user_forbidden(monkeypatch):
    """alice 已登录，显式查 bob → 403（旧实现裸读 query 直接返回 bob 持仓）。"""
    _patch(v2, monkeypatch)
    with pytest.raises(HTTPException) as ei:
        v2.portfolio_rebalance(user_id="bob", request=_req("alice"))
    assert ei.value.status_code == 403


def test_rebalance_superadmin_may_audit_others(monkeypatch):
    captured = _patch(v2, monkeypatch)
    v2.portfolio_rebalance(user_id="bob", request=_req("admin", role="superadmin"))
    assert captured["user_id"] == "bob"


# ---------------------------------------------------------------------------
# GET /llm/usage —— 计费隐私，同族收窄（此前连 request 参数都没有，裸读 query）
# ---------------------------------------------------------------------------
def _patch_llm(v2mod, monkeypatch):
    captured = {}
    def fake_summary(uid, days):
        captured["user_id"] = uid
        return {"uid": uid}
    monkeypatch.setattr(v2mod.llm, "get_usage_summary", fake_summary)
    return captured


def test_llm_usage_own_ok(monkeypatch):
    captured = _patch_llm(v2, monkeypatch)
    v2.llm_usage(user_id="alice", request=_req("alice"))
    assert captured["user_id"] == "alice"


def test_llm_usage_other_user_forbidden(monkeypatch):
    """alice 查 bob 的 token 消耗/费用 → 403（旧实现裸读 query 直接返回）。"""
    _patch_llm(v2, monkeypatch)
    with pytest.raises(HTTPException) as ei:
        v2.llm_usage(user_id="bob", request=_req("alice"))
    assert ei.value.status_code == 403


def test_llm_usage_superadmin_may_audit(monkeypatch):
    captured = _patch_llm(v2, monkeypatch)
    v2.llm_usage(user_id="bob", request=_req("admin", role="superadmin"))
    assert captured["user_id"] == "bob"

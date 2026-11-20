# -*- coding: utf-8 -*-
"""Round 18：转账归属校验必须认会话身份，不能 fail-open。

`POST /paper/transfer` 旧实现：``effective_uid = server_uid or payload.user_id``，
且 ``if effective_uid:`` 跳过校验 ——
* 认证模式下 ``request.state.user_id`` 是旧 X-User-Id 中间件字段（前端不发），
  为 None → 回落到**可伪造的** ``payload.user_id``；
* 两者都空时直接跳过校验，知道 account_id 即可搬空他人账户。

修复：改用 ``_check_resource_owner``（有会话只认会话身份，无会话才回落 payload）。

Run: ``python -m pytest update_version/backend/tests/test_paper_transfer_ownership.py``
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
    scope = {"type": "http", "method": "POST", "path": "/api/v2/paper/transfer",
             "headers": [], "query_string": b""}
    req = Request(scope)
    req.state.current_user = _Principal(uid, role)
    req.state.user_id = uid
    return req


def _patch(v2mod, monkeypatch, accounts):
    """accounts: {id: user_id}"""
    monkeypatch.setattr(v2mod, "_require_rate_limit", lambda *a, **k: None)
    monkeypatch.setattr(v2mod.pt, "get_account",
                        lambda i: ({"id": i, "user_id": accounts[i]} if i in accounts else None))
    captured = {}
    def fake_transfer(**kw):
        captured.update(kw)
        return {"ok": True}
    monkeypatch.setattr(v2mod.pt, "transfer_between_accounts", fake_transfer)
    return captured


def test_transfer_own_two_accounts_ok(monkeypatch):
    captured = _patch(v2, monkeypatch, {1: "alice", 2: "alice"})
    out = v2.paper_transfer(
        {"from_account_id": 1, "to_account_id": 2, "amount": 100, "user_id": "alice"},
        _req("alice"),
    )
    assert out == {"ok": True}, out
    assert captured["from_account_id"] == 1


def test_transfer_to_others_account_forbidden(monkeypatch):
    """alice 已登录，转入账户属于 bob → 403（旧实现 payload 伪造可绕过）。"""
    _patch(v2, monkeypatch, {1: "alice", 2: "bob"})
    with pytest.raises(HTTPException) as ei:
        v2.paper_transfer(
            {"from_account_id": 1, "to_account_id": 2, "amount": 100, "user_id": "alice"},
            _req("alice"),
        )
    assert ei.value.status_code == 403


def test_transfer_payload_spoofing_rejected(monkeypatch):
    """alice 已登录，payload 冒充 bob（账户也是 bob 的）→ 会话身份优先，仍 403。"""
    _patch(v2, monkeypatch, {1: "bob", 2: "bob"})
    with pytest.raises(HTTPException) as ei:
        v2.paper_transfer(
            {"from_account_id": 1, "to_account_id": 2, "amount": 100, "user_id": "bob"},
            _req("alice"),  # 会话是 alice，账户是 bob 的
        )
    assert ei.value.status_code == 403


def test_transfer_superadmin_may_cross(monkeypatch):
    _patch(v2, monkeypatch, {1: "alice", 2: "bob"})
    out = v2.paper_transfer(
        {"from_account_id": 1, "to_account_id": 2, "amount": 100, "user_id": "alice"},
        _req("admin", role="superadmin"),
    )
    assert out == {"ok": True}, out


def test_transfer_missing_account_404(monkeypatch):
    _patch(v2, monkeypatch, {1: "alice"})
    with pytest.raises(HTTPException) as ei:
        v2.paper_transfer(
            {"from_account_id": 1, "to_account_id": 999, "amount": 100, "user_id": "alice"},
            _req("alice"),
        )
    assert ei.value.status_code == 404

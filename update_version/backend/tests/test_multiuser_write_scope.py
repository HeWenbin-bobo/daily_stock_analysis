# -*- coding: utf-8 -*-
"""Authenticated writes must use the session identity, not a payload field.

Read scoping (``test_multiuser_read_scope.py``) closed the read side. The write
side still trusted ``payload["user_id"]`` in several handlers, so an ordinary
logged-in user could:

  * add/create notification channels for another ``user_id``
  * create alert rules for another ``user_id``
  * create paper-trading accounts for another ``user_id``
  * add portfolio holdings into another ``user_id``'s book
  * create community shares attributed to another ``user_id``

The rule now: with a session, the effective owner is the session user (a
mismatched explicit ``user_id`` is 403). ``ADMIN_AUTH_ENABLED=false`` keeps the
previous payload-driven behaviour.

Run: ``python -m pytest update_version/backend/tests/test_multiuser_write_scope.py``
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest
from fastapi import HTTPException

from api import endpoints_v2 as api
from modules import alerts_engine as ae
from modules import paper_trading as pt
from core import notifier


def _request(user_id: str | None, role: str = "user"):
    principal = SimpleNamespace(id=user_id, role=role) if user_id else None
    return SimpleNamespace(state=SimpleNamespace(
        user_id=user_id, current_user=principal,
        client=SimpleNamespace(host="127.0.0.1"),
    ))


# ---------------------------------------------------------------- notifications
def test_notification_channel_uses_session_owner(monkeypatch):
    made = {}

    def fake_add_channel(**kwargs):
        made.update(kwargs)
        return 1

    monkeypatch.setattr(notifier, "add_channel", fake_add_channel)
    monkeypatch.setattr(api.audit, "record", lambda **kw: None)
    # 前端会显式带上自己（旧版本占位 identity）—— 必须归一为会话用户
    api.add_notification_channel(
        {"user_id": "real-user", "channel_type": "dingtalk",
         "target": "https://example.invalid/hook"},
        request=_request("real-user"),
    )
    assert made.get("user_id") == "real-user"
    # 伪装成他人必须被拒
    with pytest.raises(HTTPException) as caught:
        api.add_notification_channel(
            {"user_id": "someone-else", "channel_type": "dingtalk",
             "target": "https://example.invalid/hook"},
            request=_request("real-user"),
        )
    assert caught.value.status_code == 403


# ---------------------------------------------------------------------- alerts
def test_alert_rule_uses_session_owner(monkeypatch):
    made = {}
    monkeypatch.setattr(ae, "create_rule", lambda **kw: made.update(kw) or 7)
    monkeypatch.setattr(api.audit, "record", lambda **kw: None)
    api.create_alert_rule(
        {"user_id": "real-user", "name": "r", "rule_type": "ma_break"},
        request=_request("real-user"),
    )
    assert made["user_id"] == "real-user"


def test_alert_rule_rejects_another_known_account(monkeypatch):
    monkeypatch.setattr(ae, "create_rule", lambda **kw: 7)
    monkeypatch.setattr(api.audit, "record", lambda **kw: None)
    with pytest.raises(HTTPException) as caught:
        api.create_alert_rule(
            {"user_id": "victim", "name": "r", "rule_type": "ma_break"},
            request=_request("attacker"),
        )
    assert caught.value.status_code == 403


# ---------------------------------------------------------------- paper trading
def test_paper_account_uses_session_owner(monkeypatch):
    made = {}
    monkeypatch.setattr(pt, "list_accounts", lambda uid: [])
    monkeypatch.setattr(pt, "create_account", lambda **kw: made.update(kw) or 11)
    monkeypatch.setattr(api.audit, "record", lambda **kw: None)
    api.create_paper_account(
        {"user_id": "real-user", "name": "acct"}, request=_request("real-user"),
    )
    assert made["user_id"] == "real-user"


def test_paper_trade_requires_the_session_owner(monkeypatch):
    """下单只能落到自己的账户上。"""
    account = {"id": 5, "user_id": "victim"}
    monkeypatch.setattr(pt, "get_account", lambda aid: account)
    with pytest.raises(HTTPException) as caught:
        api.place_paper_order(
            5,
            {"user_id": "attacker", "symbol": "600519", "side": "buy",
             "quantity": 100, "price": 10.0},
            request=_request("attacker"),
        )
    assert caught.value.status_code == 403


# ------------------------------------------------------------------- portfolio
def test_portfolio_holding_writes_into_the_session_book(monkeypatch):
    made = {}
    monkeypatch.setattr(api.pf, "add_holding", lambda **kw: made.update(kw) or 3)
    monkeypatch.setattr(api.audit, "record", lambda **kw: None)
    api.add_portfolio_holding(
        {"user_id": "real-user", "symbol": "600519", "cost": 10.0, "quantity": 100},
        _request("real-user"),
    )
    assert made["user_id"] == "real-user"


# -------------------------------------------------------------------- community
def test_community_share_requires_the_session_owner(monkeypatch):
    monkeypatch.setattr(api.cm, "create_share", lambda **kw: {"share_token": "t"})
    monkeypatch.setattr(api.audit, "record", lambda **kw: None)
    with pytest.raises(HTTPException) as caught:
        api.create_community_share(
            {"user_id": "victim", "resource_type": "analysis_run", "resource_id": "x"},
            request=_request("attacker"),
        )
    assert caught.value.status_code == 403


def test_unauthenticated_local_mode_keeps_payload_owner(monkeypatch):
    made = {}
    monkeypatch.setattr(ae, "create_rule", lambda **kw: made.update(kw) or 7)
    monkeypatch.setattr(api.audit, "record", lambda **kw: None)
    api.create_alert_rule(
        {"user_id": "local-user", "name": "r", "rule_type": "ma_break"},
        request=_request(None),
    )
    assert made["user_id"] == "local-user"

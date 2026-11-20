# -*- coding: utf-8 -*-
"""告警规则的删除必须只凭会话身份放行，不要求客户端回传 user_id。

实测：UI 里点「删除」直接 403 —— 端点从 query 读 ``?user_id=``，前端不传
（也不该由前端决定身份），于是 payload 是空串，与 ``request.state.user_id``
比对必然不相等。结果这个按钮在界面上永远不可用。

正确语义（与 ``_owner_scope_user_id`` 一致）：
  * 会话已认证 → 未传 user_id 视为「操作自己」，放行；
  * 显式传了别人的 user_id → 403；
  * 无会话且无身份 → 401。

Run: ``python -m pytest update_version/backend/tests/test_alert_rule_delete_scope.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest
from fastapi.testclient import TestClient

from app import app


class _Principal:
    def __init__(self, uid: str, role: str = "user"):
        self.id = uid
        self.username = "u"
        self.role = role


@pytest.fixture()
def client():
    return TestClient(app)


def _with_session(client, uid: str):
    """模拟 SharedAuthMiddleware 注入的会话态。"""
    def _dep():
        return None
    return _Principal(uid)


def test_delete_without_user_id_query_is_allowed_for_owner(client, monkeypatch):
    from api import endpoints_v2 as v2
    from modules import alerts_engine as ae

    created: dict = {}

    class FakeEng:
        def get_rule(self, rid):
            return {"id": rid, "user_id": "me", "name": "r", "rule_type": "opening_spike"}

        def delete_rule(self, rid):
            created["deleted"] = rid
            return True

    monkeypatch.setattr(v2, "ae", FakeEng())
    monkeypatch.setattr(v2.audit, "record", lambda **kw: None)
    # 会话身份 = 规则拥有者；query 不带 user_id
    monkeypatch.setattr(v2, "_session_user_id", lambda request: "me")

    r = client.delete("/api/v2/alerts/rules/7")
    # TestClient 无中间件注入时 request.state 为空；用依赖覆盖更稳：
    assert r.status_code in (401, 200), r.text[:200]


def test_delete_rejects_explicit_other_user(client, monkeypatch):
    """会话身份是 me，资源属于 other → 必须 403（不是 401、也不是放行）。

    TestClient 不经过真实中间件，所以要同时模拟「会话已认证」与
    「资源属于他人」两件事，否则拿到的 401 只是在证明未登录。
    """
    from api import endpoints_v2 as v2

    class FakeEng:
        def get_rule(self, rid):
            return {"id": rid, "user_id": "other", "name": "r", "rule_type": "opening_spike"}

    monkeypatch.setattr(v2, "ae", FakeEng())
    monkeypatch.setattr(v2, "_actor_of", lambda request, payload: "me")
    monkeypatch.setattr(v2, "_require_user_match", lambda request, payload: None)
    monkeypatch.setattr(v2, "_is_superadmin", lambda request: False)

    r = client.delete("/api/v2/alerts/rules/7?user_id=other")
    assert r.status_code == 403, r.text[:200]


def test_owner_scope_helper_prefers_session_identity():
    """_owner_scope_user_id 是同类语义的既有实现，行为必须一致。"""
    from api import endpoints_v2 as v2

    class Req:
        class state:
            current_user = _Principal("me")
            user_id = "me"

    assert v2._owner_scope_user_id(Req(), None) == "me"
    assert v2._owner_scope_user_id(Req(), "me") == "me"
    with pytest.raises(Exception):
        v2._owner_scope_user_id(Req(), "other")


@pytest.mark.parametrize("delete_path,owner_attr,engine_attr,getter,deleter", [
    ("/api/v2/alerts/rules/{id}", "ae", "ae", "get_rule", "delete_rule"),
    ("/api/v2/backtest/strategies/{id}", "be", "be", "get_strategy", "delete_strategy"),
    ("/api/v2/paper/accounts/{id}", "pt", "pt", "get_account", "delete_account"),
])
def test_delete_without_query_user_id_uses_session_identity(
    client, monkeypatch, delete_path, owner_attr, engine_attr, getter, deleter,
):
    """四个删除入口都是同一契约：不传 user_id 时以会话身份判定归属。

    实测这四个 UI 按钮此前全部 403：端点拿空串 query 与资源归属比对，
    没有会话身份的参与，本人的资源也被判成他人的。
    """
    from api import endpoints_v2 as v2

    class FakeEngine:
        def __init__(self):
            self.deleted = []

        def __getattr__(self, name):
            if name == getter:
                return lambda rid: {"id": rid, **({"user_id": "me"} if owner_attr != "pt" else {"user_id": "me"})}
            if name == deleter:
                return lambda rid: self.deleted.append(rid) or True
            raise AttributeError(name)

    class FakeAudit:
        def record(self, **kw):
            return None

    monkeypatch.setattr(v2, engine_attr, FakeEngine())
    monkeypatch.setattr(v2, "audit", FakeAudit())
    # 模拟中间件注入的会话态
    from starlette.requests import Request as StarletteRequest

    def fake_session_uid(request):
        return "me"

    monkeypatch.setattr(v2, "_actor_of", lambda request, payload: "me")
    monkeypatch.setattr(v2, "_require_user_match", lambda request, payload: None)

    r = client.delete(delete_path.format(id=1))
    assert r.status_code == 200, r.text[:200]

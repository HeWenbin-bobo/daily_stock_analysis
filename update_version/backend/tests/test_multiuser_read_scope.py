# -*- coding: utf-8 -*-
"""Authenticated reads must be scoped to the caller, not to a query parameter.

Pre-fix behaviour (measured against the running QA container with an ordinary
``qa_final_session`` account):

  GET /api/v2/backtest/strategies          -> every user's strategies
  GET /api/v2/backtest/hyperopt/runs       -> every user's optimisation runs
  GET /api/v2/paper/accounts               -> every user's paper accounts
  GET /api/v2/portfolio/holdings?user_id=X -> X's holdings, whoever X is
  GET /api/v2/backtest/strategies/{id}     -> any strategy by id, no owner check

``SharedAuthMiddleware`` already puts the real session principal in
``request.state.user_id``; these handlers simply never used it. The rule now:
when a principal exists, reads are filtered to it (and a mismatched explicit
``user_id`` is a 403). Unauthenticated local mode keeps its previous
query-parameter behaviour.

Run: ``python -m pytest update_version/backend/tests/test_multiuser_read_scope.py``
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest
from fastapi import HTTPException
from types import SimpleNamespace

from api import endpoints_v2 as api
from modules import backtest_engine as be
from modules import paper_trading as pt


def _request(user_id: str | None, role: str = "user"):
    principal = SimpleNamespace(id=user_id, role=role) if user_id else None
    return SimpleNamespace(state=SimpleNamespace(user_id=user_id, current_user=principal))


def _make_strategy(owner: str, name: str) -> int:
    return be.create_strategy(owner, name, "收盘价上穿 20 日均线")


def test_strategy_list_is_scoped_to_the_session_owner():
    mine = _make_strategy("u_scope_a", "scope_a")
    theirs = _make_strategy("u_scope_b", "scope_b")
    try:
        result = api.list_backtest_strategies(request=_request("u_scope_a"))
        ids = {s["id"] for s in result["strategies"]}
        assert mine in ids
        assert theirs not in ids, "普通用户读到了他人的策略列表"
    finally:
        be.delete_strategy(mine)
        be.delete_strategy(theirs)


def test_strategy_list_rejects_a_claimed_other_account():
    with pytest.raises(HTTPException) as caught:
        api.list_backtest_strategies("u_scope_b", request=_request("u_scope_a"))
    assert caught.value.status_code == 403


def test_strategy_detail_requires_ownership():
    mine = _make_strategy("u_scope_a", "scope_a")
    try:
        assert api.get_backtest_strategy(mine, request=_request("u_scope_a"))["id"] == mine
        with pytest.raises(HTTPException) as caught:
            api.get_backtest_strategy(mine, request=_request("u_scope_b"))
        assert caught.value.status_code == 403
    finally:
        be.delete_strategy(mine)


def test_hyperopt_runs_and_epochs_require_ownership():
    mine = _make_strategy("u_scope_a", "scope_a")
    conn = be.get_conn()
    try:
        run_id = conn.execute(
            """INSERT INTO hyperopt_run
               (strategy_id, user_id, symbol, epochs, loss_fn, status, created_at)
               VALUES (?,?,?,?,?,?,?)""",
            (mine, "u_scope_a", "600519", 5, "sharpe", "completed", time.time()),
        ).lastrowid
        conn.commit()
    finally:
        conn.close()
    try:
        assert api.get_hyperopt_run(run_id, request=_request("u_scope_a"))["id"] == run_id
        assert api.get_hyperopt_epochs(run_id, limit=100, request=_request("u_scope_a"))["epochs"] == []
        for call in (
            lambda: api.get_hyperopt_run(run_id, request=_request("u_scope_b")),
            lambda: api.get_hyperopt_epochs(run_id, limit=100, request=_request("u_scope_b")),
        ):
            with pytest.raises(HTTPException) as caught:
                call()
            assert caught.value.status_code == 403
        listed = api.list_hyperopt_runs(limit=20, request=_request("u_scope_b"))
        assert all(r["id"] != run_id for r in listed["runs"])
    finally:
        be.delete_strategy(mine)


def test_paper_accounts_are_scoped_to_the_session_owner():
    mine = pt.create_account("u_scope_a", "scope_paper_a", 100000.0)
    theirs = pt.create_account("u_scope_b", "scope_paper_b", 100000.0)
    try:
        listed = api.list_paper_accounts(request=_request("u_scope_a"))
        ids = {a["id"] for a in listed["accounts"]}
        assert mine in ids
        assert theirs not in ids
    finally:
        pt.delete_account(mine)
        pt.delete_account(theirs)


def test_portfolio_holdings_and_overview_use_the_session_owner():
    from api import endpoints_v2

    request = _request("u_scope_a")
    with pytest.raises(HTTPException) as caught:
        endpoints_v2.list_portfolio_holdings("u_scope_b", request)
    assert caught.value.status_code == 403
    with pytest.raises(HTTPException) as caught:
        endpoints_v2.portfolio_overview("u_scope_b", request)
    assert caught.value.status_code == 403


def test_alert_and_notification_reads_are_scoped():
    rule_id = api.ae.create_rule("u_scope_a", "scope_rule", "ma_break", {}, enabled=False)
    try:
        mine = api.list_alert_rules(request=_request("u_scope_a"))
        theirs = api.list_alert_rules(request=_request("u_scope_b"))
        assert any(r["id"] == rule_id for r in mine["rules"])
        assert all(r["id"] != rule_id for r in theirs["rules"])
        assert api.list_alert_rules(request=_request("u_scope_b", role="superadmin")).get("rules") is not None
    finally:
        api.ae.delete_rule(rule_id)


def test_p0_portfolio_reads_are_scoped_to_the_session_owner(monkeypatch):
    """P0 组合域与 v2 组合域同属账户数据，读端点也不能整库返回。"""
    from api import endpoints_v2

    accounts = [
        {"id": 1, "owner_id": "u_scope_a", "name": "a", "is_active": True},
        {"id": 2, "owner_id": "u_scope_b", "name": "b", "is_active": True},
    ]
    captured = {}

    class FakeService:
        def list_accounts(self, include_inactive: bool = False):
            return list(accounts)

        def get_portfolio_snapshot(self, *, account_id=None, cost_method="fifo", include_realtime=False):
            captured["account_id"] = account_id
            return {"account_id": account_id}

    monkeypatch.setattr(endpoints_v2, "_get_pf_service", lambda: FakeService())
    listed = endpoints_v2.portfolio_p0_list_accounts(request=_request("u_scope_a"))
    assert [a["id"] for a in listed["accounts"]] == [1]
    # 他人账户 id：拒绝，而不是静默返回空快照
    with pytest.raises(HTTPException) as caught:
        endpoints_v2.portfolio_p0_snapshot(account_id=2, request=_request("u_scope_a"))
    assert caught.value.status_code == 403
    # 自己的账户仍可读
    endpoints_v2.portfolio_p0_snapshot(account_id=1, request=_request("u_scope_a"))
    assert captured["account_id"] == 1


def test_p0_snapshot_without_account_id_only_aggregates_the_callers_accounts(monkeypatch):
    """无 account_id 时上游会聚合**全部**账户，这里必须先收窄成调用方自己的。"""
    from api import endpoints_v2

    accounts = [
        {"id": 1, "owner_id": "u_scope_a", "name": "a", "is_active": True},
        {"id": 2, "owner_id": "u_scope_b", "name": "b", "is_active": True},
    ]
    seen = []

    class FakeService:
        def list_accounts(self, include_inactive: bool = False):
            return list(accounts)

        def get_portfolio_snapshot(self, *, account_id=None, cost_method="fifo", include_realtime=False):
            seen.append(account_id)
            return {"account_id": account_id}

    monkeypatch.setattr(endpoints_v2, "_get_pf_service", lambda: FakeService())
    endpoints_v2.portfolio_p0_snapshot(request=_request("u_scope_a"))
    assert seen == [1], "无 account_id 时聚合了他人账户"

    seen.clear()
    merged = endpoints_v2.portfolio_p0_snapshot(request=_request("u_scope_a"))
    assert merged["account_count"] == 1
    assert "limitations" in merged and "data_quality" in merged


def test_created_p0_account_is_owned_by_the_session(monkeypatch):
    from api import endpoints_v2

    created = {}

    class FakeService:
        def create_account(self, **kwargs):
            created.update(kwargs)
            return {"id": 9, "owner_id": kwargs.get("owner_id")}

    monkeypatch.setattr(endpoints_v2, "_get_pf_service", lambda: FakeService())
    monkeypatch.setattr(endpoints_v2.audit, "record", lambda **kwargs: None)
    # 正常路径：不声明 owner_id → 账户归当前会话
    endpoints_v2.portfolio_p0_create_account(
        {"name": "新账户", "market": "cn"}, request=_request("u_scope_a"),
    )
    assert created["owner_id"] == "u_scope_a"
    # 显式声明他人 owner_id → 拒绝，而不是静默改写成自己
    with pytest.raises(HTTPException) as caught:
        endpoints_v2.portfolio_p0_create_account(
            {"name": "别人的账户", "market": "cn", "owner_id": "u_scope_b"},
            request=_request("u_scope_a"),
        )
    assert caught.value.status_code == 403


def test_unauthenticated_local_mode_keeps_query_semantics(monkeypatch):
    """Explicit ADMIN_AUTH_ENABLED=false deployment must not start returning 401."""
    strategy = _make_strategy("u_scope_local", "scope_local")
    try:
        result = api.list_backtest_strategies("u_scope_local", request=_request(None))
        assert any(s["id"] == strategy for s in result["strategies"])
    finally:
        be.delete_strategy(strategy)


def test_deep_research_report_endpoint_is_rate_limited(monkeypatch):
    """GET /deep-research/{code}/report 会跑完整的深度研究（最坏 300s LLM）。

    它原先既无限流也不复用缓存：任何人循环请求就能把线程池和 LLM 配额打满。
    这里断言它与 POST /deep-research 共用同一份限流预算。
    """
    from api import endpoints_v2 as api

    calls = []

    def fake_limit(request, key):
        calls.append(key)
        return None

    def fake_deep(code, name="", prefer_provider=None):
        return {"code": code, "mocked": True, "scores": []}

    monkeypatch.setattr(api, "_require_rate_limit", fake_limit)
    monkeypatch.setattr(api, "deep_research", fake_deep)
    monkeypatch.setattr(api, "generate_markdown_report", lambda r: "# ok")
    request = SimpleNamespace(state=SimpleNamespace(current_user=None, user_id=None),
                              client=SimpleNamespace(host="127.0.0.1"))
    api.research_deep_report("600519", request=request)
    assert any("deep-research" in c for c in calls), f"该端点未走限流: {calls}"

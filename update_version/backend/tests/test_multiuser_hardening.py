# -*- coding: utf-8 -*-
"""Hardening regressions found during the 2026-12-22 Docker QA round.

* Shared auth volume is mounted read-only in the extended app: AuthService /
  CaptchaService must not fail at init when the store is read-only.
* ``POST /api/v2/backtest/compare-results`` must reject a result owned by
  another account (IDOR), while keeping the legacy 200 + error payload for
  non-existent ids.
* ``GET /api/v2/portfolio-p0/accounts`` lets the superadmin audit every
  account (including legacy rows without owner).
* ``POST /api/v2/alerts/rules/bulk-toggle`` uses the session identity and
  allows the superadmin to act across accounts.
"""
from __future__ import annotations

import os
import sqlite3
import stat
import sys
import time
from pathlib import Path
from types import SimpleNamespace

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest
from fastapi import HTTPException

from api import endpoints_v2 as api
from modules import backtest_engine as be


def _request(user_id: str | None, role: str = "user"):
    principal = SimpleNamespace(id=user_id, role=role) if user_id else None
    return SimpleNamespace(
        state=SimpleNamespace(user_id=user_id, current_user=principal),
        client=SimpleNamespace(host="127.0.0.1"),
        headers={},
    )


def test_auth_service_tolerates_read_only_store(tmp_path):
    from src.services.auth_service import AuthService

    db = tmp_path / "auth_accounts.db"
    service = AuthService(db)
    admin = service.ensure_superadmin("admin", "password123")
    session = service.create_session(admin.id)
    os.chmod(db, stat.S_IREAD)
    try:
        readonly = AuthService(db)
        assert readonly.get_principal(session.token) == admin
        assert readonly.authenticate("admin", "password123") == admin
        # Best-effort audit write must not raise on a read-only store.
        readonly.record_audit("login", actor_username="admin")
    finally:
        os.chmod(db, stat.S_IREAD | stat.S_IWRITE)


def test_captcha_service_tolerates_read_only_store(tmp_path):
    from src.services.captcha_service import CaptchaService

    db = tmp_path / "auth_accounts.db"
    CaptchaService(db)
    os.chmod(db, stat.S_IREAD)
    try:
        CaptchaService(db)  # schema setup is skipped, constructor must not raise
    finally:
        os.chmod(db, stat.S_IREAD | stat.S_IWRITE)


def _insert_result(owner: str) -> int:
    conn = be.get_conn()
    try:
        cur = conn.execute(
            """INSERT INTO backtest_result
               (strategy_id, user_id, symbol, start_date, end_date, status, created_at)
               VALUES (?,?,?,?,?,?,?)""",
            (0, owner, "600519", "2026-01-01", "2026-02-01", "completed", time.time()),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def test_compare_results_rejects_other_users_result():
    mine = _insert_result("u_cmp_a")
    also_mine = _insert_result("u_cmp_a")
    theirs = _insert_result("u_cmp_b")
    try:
        api.compare_backtest_results(
            {"result_id_a": mine, "result_id_b": also_mine}, request=_request("u_cmp_a")
        )
        # Comparing one own result with someone else's result must be rejected.
        with pytest.raises(HTTPException) as caught:
            api.compare_backtest_results(
                {"result_id_a": mine, "result_id_b": theirs}, request=_request("u_cmp_a")
            )
        assert caught.value.status_code == 403
        with pytest.raises(HTTPException) as caught:
            api.compare_backtest_results(
                {"result_id_a": mine, "result_id_b": theirs}, request=_request("u_cmp_b")
            )
        assert caught.value.status_code == 403
        # Non-existent ids keep the legacy 200 + error payload.
        api.compare_backtest_results(
            {"result_id_a": 987654, "result_id_b": 987655}, request=_request("u_cmp_a")
        )
    finally:
        conn = be.get_conn()
        try:
            conn.execute(
                "DELETE FROM backtest_result WHERE id IN (?, ?, ?)", (mine, also_mine, theirs)
            )
            conn.commit()
        finally:
            conn.close()


def test_p0_accounts_superadmin_sees_every_account(monkeypatch):
    class FakeService:
        def list_accounts(self):
            return [
                {"id": 1, "owner_id": "u_p0_a", "name": "a"},
                {"id": 2, "owner_id": None, "name": "legacy"},
            ]

    monkeypatch.setattr(api, "_get_pf_service", lambda: FakeService())
    listed = api.portfolio_p0_list_accounts(request=_request("admin", role="superadmin"))
    assert {a["id"] for a in listed["accounts"]} == {1, 2}
    normal = api.portfolio_p0_list_accounts(request=_request("u_p0_a"))
    assert [a["id"] for a in normal["accounts"]] == [1]


def test_bulk_toggle_superadmin_can_toggle_others_and_user_cannot(monkeypatch):
    rules = {1: {"id": 1, "user_id": "u_bt_a"}, 2: {"id": 2, "user_id": "u_bt_b"}}
    toggled = []
    monkeypatch.setattr(api.ae, "get_rule", lambda rid: rules.get(rid))
    monkeypatch.setattr(api.ae, "bulk_toggle", lambda ids, enabled: toggled.extend(ids) or len(ids))

    with pytest.raises(HTTPException) as caught:
        api.alerts_bulk_toggle(
            {"rule_ids": [1, 2], "enabled": True}, request=_request("u_bt_a")
        )
    assert caught.value.status_code == 403

    result = api.alerts_bulk_toggle(
        {"rule_ids": [1, 2], "enabled": True}, request=_request("admin", role="superadmin")
    )
    assert result["affected"] == 2
    assert toggled == [1, 2]

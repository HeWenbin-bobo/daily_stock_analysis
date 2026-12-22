# -*- coding: utf-8 -*-
"""Main-app multi-user data isolation: session owner scopes every business table."""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import src.auth as auth
from api.app import create_app
from src.config import Config
from src.storage import DatabaseManager


@pytest.fixture()
def app_client(tmp_path: Path, monkeypatch):
    env_path = tmp_path / ".env"
    db_path = tmp_path / "isolation.db"
    env_path.write_text(
        "\n".join(
            [
                "STOCK_LIST=600519",
                "ADMIN_AUTH_ENABLED=true",
                f"DATABASE_PATH={db_path}",
                f"DSA_AUTH_DATA_DIR={tmp_path / 'auth'}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ENV_FILE", str(env_path))
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("DSA_AUTH_DATA_DIR", str(tmp_path / "auth"))
    auth._auth_enabled = None
    auth._auth_service = None
    auth._captcha_service = None
    Config.reset_instance()
    DatabaseManager.reset_instance()
    app = create_app(static_dir=tmp_path / "empty-static")
    yield TestClient(app), tmp_path
    DatabaseManager.reset_instance()
    Config.reset_instance()
    auth._auth_enabled = None
    auth._auth_service = None


def _login(client: TestClient, username: str, password: str) -> None:
    challenge = auth.get_captcha_service().issue_for_test("login", "A2B3C")
    resp = client.post(
        "/api/v1/auth/login",
        json={
            "username": username,
            "password": password,
            "captchaId": challenge.id,
            "captchaAnswer": "A2B3C",
        },
    )
    assert resp.status_code == 200, resp.text


def _setup_users(client: TestClient):
    challenge = auth.get_captcha_service().issue_for_test("login", "A2B3C")
    resp = client.post(
        "/api/v1/auth/login",
        json={
            "username": "admin",
            "password": "password123",
            "passwordConfirm": "password123",
            "captchaId": challenge.id,
            "captchaAnswer": "A2B3C",
        },
    )
    assert resp.status_code == 200, resp.text
    service = auth.get_auth_service()
    admin = service.list_users()[0]
    alice = service.create_user(admin.id, "alice", "password123")
    bob = service.create_user(admin.id, "bob", "password123")
    return admin, alice, bob


def _new_client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(static_dir=tmp_path / "empty-static"))


def test_alerts_are_isolated_per_user_and_superadmin_sees_all(app_client):
    client, tmp_path = app_client
    admin, alice, bob = _setup_users(client)

    alice_client = _new_client(tmp_path)
    _login(alice_client, "alice", "password123")
    created = alice_client.post(
        "/api/v1/alerts/rules",
        json={
            "name": "alice-rule",
            "target_scope": "single_symbol",
            "target": "600519",
            "alert_type": "price_cross",
            "parameters": {"direction": "above", "price": 1800},
            "severity": "warning",
        },
    )
    assert created.status_code == 200, created.text
    rule_id = created.json()["id"]

    bob_client = _new_client(tmp_path)
    _login(bob_client, "bob", "password123")
    listed = bob_client.get("/api/v1/alerts/rules").json()
    assert listed["total"] == 0
    assert bob_client.get(f"/api/v1/alerts/rules/{rule_id}").status_code == 403
    assert bob_client.delete(f"/api/v1/alerts/rules/{rule_id}").status_code == 403

    assert alice_client.get(f"/api/v1/alerts/rules/{rule_id}").status_code == 200
    admin_view = client.get("/api/v1/alerts/rules").json()
    assert admin_view["total"] == 1
    assert admin_view["items"][0]["id"] == rule_id


def test_legacy_empty_owner_rows_are_invisible_to_regular_users(app_client):
    client, tmp_path = app_client
    admin, alice, bob = _setup_users(client)
    db = DatabaseManager.get_instance()
    from src.repositories.alert_repo import AlertRepository

    AlertRepository(db).create_rule(
        {
            "user_id": "",
            "name": "legacy",
            "target_scope": "single_symbol",
            "target": "000001",
            "alert_type": "price_cross",
            "parameters": "{}",
            "severity": "warning",
            "enabled": True,
            "source": "api",
        }
    )
    alice_client = _new_client(tmp_path)
    _login(alice_client, "alice", "password123")
    assert alice_client.get("/api/v1/alerts/rules").json()["total"] == 0
    admin_view = client.get("/api/v1/alerts/rules").json()
    assert admin_view["total"] == 1


def test_portfolio_accounts_are_scoped_to_creator(app_client):
    client, tmp_path = app_client
    admin, alice, bob = _setup_users(client)

    alice_client = _new_client(tmp_path)
    _login(alice_client, "alice", "password123")
    created = alice_client.post(
        "/api/v1/portfolio/accounts",
        json={"name": "alice-account", "market": "cn", "base_currency": "CNY"},
    )
    assert created.status_code == 200, created.text
    account_id = created.json()["id"]
    assert created.json()["owner_id"] == alice.id

    bob_client = _new_client(tmp_path)
    _login(bob_client, "bob", "password123")
    assert bob_client.get("/api/v1/portfolio/accounts").json()["accounts"] == []
    assert bob_client.delete(f"/api/v1/portfolio/accounts/{account_id}").status_code == 403

    assert len(alice_client.get("/api/v1/portfolio/accounts").json()["accounts"]) == 1
    admin_accounts = client.get("/api/v1/portfolio/accounts").json()["accounts"]
    assert [a["id"] for a in admin_accounts] == [account_id]


def test_analysis_history_is_scoped_to_owner(app_client):
    client, tmp_path = app_client
    admin, alice, bob = _setup_users(client)
    db = DatabaseManager.get_instance()
    from datetime import datetime
    from src.storage import AnalysisHistory

    with db.get_session() as session:
        session.add_all(
            [
                AnalysisHistory(user_id=alice.id, query_id="q-alice", code="600519", name="alice-report", report_type="simple", analysis_summary="a"),
                AnalysisHistory(user_id=bob.id, query_id="q-bob", code="000001", name="bob-report", report_type="simple", analysis_summary="b"),
                AnalysisHistory(user_id="", query_id="q-legacy", code="300750", name="legacy-report", report_type="simple", analysis_summary="l"),
            ]
        )
        session.commit()

    alice_client = _new_client(tmp_path)
    _login(alice_client, "alice", "password123")
    items = alice_client.get("/api/v1/history").json()["items"]
    assert [i["query_id"] for i in items] == ["q-alice"]

    bob_client = _new_client(tmp_path)
    _login(bob_client, "bob", "password123")
    items = bob_client.get("/api/v1/history").json()["items"]
    assert [i["query_id"] for i in items] == ["q-bob"]

    # Superadmin sees every user's history.
    admin_items = client.get("/api/v1/history").json()["items"]
    assert {i["query_id"] for i in admin_items} == {"q-alice", "q-bob", "q-legacy"}


def test_decision_signals_are_isolated(app_client):
    client, tmp_path = app_client
    admin, alice, bob = _setup_users(client)
    alice_client = _new_client(tmp_path)
    _login(alice_client, "alice", "password123")
    created = alice_client.post(
        "/api/v1/decision-signals",
        json={
            "stock_code": "600519",
            "market": "cn",
            "source_type": "analysis",
            "trigger_source": "api",
            "action": "buy",
            "confidence": 0.7,
            "score": 80,
        },
    )
    assert created.status_code == 200, created.text
    signal_id = created.json()["item"]["id"]

    bob_client = _new_client(tmp_path)
    _login(bob_client, "bob", "password123")
    assert bob_client.get("/api/v1/decision-signals").json()["total"] == 0
    assert bob_client.get(f"/api/v1/decision-signals/{signal_id}").status_code == 403

    assert alice_client.get(f"/api/v1/decision-signals/{signal_id}").status_code == 200
    assert client.get("/api/v1/decision-signals").json()["total"] == 1


def test_screening_history_is_isolated(app_client):
    client, tmp_path = app_client
    admin, alice, bob = _setup_users(client)
    db = DatabaseManager.get_instance()
    db.save_screening_run({"run_id": "run-alice", "strategy": "dual_low", "market": "cn", "candidates": []}, user_id=alice.id)
    db.save_screening_run({"run_id": "run-bob", "strategy": "dual_low", "market": "cn", "candidates": []}, user_id=bob.id)

    alice_client = _new_client(tmp_path)
    _login(alice_client, "alice", "password123")
    payload = alice_client.get("/api/v1/screening/history").json()
    assert payload.get("enabled") is False or payload.get("runs") in ([], None)
    # history endpoint requires screening enabled in config; check storage-level isolation directly
    runs = db.list_screening_runs(limit=10, user_id=alice.id)
    assert [r["run_id"] for r in runs] == ["run-alice"]
    assert db.get_screening_run("run-bob", user_id=alice.id) is None


def test_llm_usage_is_scoped(app_client):
    client, tmp_path = app_client
    admin, alice, bob = _setup_users(client)
    db = DatabaseManager.get_instance()
    db.record_llm_usage("analysis", "m1", 10, 20, 30, user_id=alice.id)
    db.record_llm_usage("analysis", "m1", 100, 200, 300, user_id=bob.id)

    alice_client = _new_client(tmp_path)
    _login(alice_client, "alice", "password123")
    summary = alice_client.get("/api/v1/usage/summary?period=all").json()
    assert summary["total_tokens"] == 30

    admin_summary = client.get("/api/v1/usage/summary?period=all").json()
    assert admin_summary["total_tokens"] == 330


def test_watchlist_is_per_user(app_client):
    client, tmp_path = app_client
    admin, alice, bob = _setup_users(client)

    alice_client = _new_client(tmp_path)
    _login(alice_client, "alice", "password123")
    resp = alice_client.post("/api/v1/stocks/watchlist/add", json={"stock_code": "600519"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["stock_codes"] == ["600519"]

    bob_client = _new_client(tmp_path)
    _login(bob_client, "bob", "password123")
    assert bob_client.get("/api/v1/stocks/watchlist").json()["stock_codes"] == []
    bob_client.post("/api/v1/stocks/watchlist/add", json={"stock_code": "000001"})
    assert bob_client.get("/api/v1/stocks/watchlist").json()["stock_codes"] == ["000001"]

    assert alice_client.get("/api/v1/stocks/watchlist").json()["stock_codes"] == ["600519"]
    alice_client.post("/api/v1/stocks/watchlist/remove", json={"stock_code": "600519"})
    assert alice_client.get("/api/v1/stocks/watchlist").json()["stock_codes"] == []
    assert bob_client.get("/api/v1/stocks/watchlist").json()["stock_codes"] == ["000001"]


def test_huge_page_number_does_not_500(app_client):
    client, tmp_path = app_client
    admin, alice, bob = _setup_users(client)
    alice_client = _new_client(tmp_path)
    _login(alice_client, "alice", "password123")
    huge = "9" * 21
    for path in (
        f"/api/v1/history?page={huge}",
        f"/api/v1/alerts/rules?page={huge}",
        f"/api/v1/portfolio/trades?page={huge}",
        f"/api/v1/decision-signals?page={huge}",
    ):
        resp = alice_client.get(path)
        assert resp.status_code == 200, f"{path} -> {resp.status_code}: {resp.text[:200]}"

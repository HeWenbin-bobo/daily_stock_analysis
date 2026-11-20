"""Session identity, not X-User-Id, is authoritative in update_version."""
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from fastapi import HTTPException
from types import SimpleNamespace

from core import shared_auth
from src import auth


def test_extension_uses_actual_principal_and_ignores_spoofed_header(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(auth, "_get_data_dir", lambda: tmp_path)
    service = auth.get_auth_service()
    admin = service.ensure_superadmin("admin", "password123")
    user = service.create_user(admin.id, "alice", "password123")
    monkeypatch.setattr(shared_auth, "is_auth_enabled", lambda: True)
    monkeypatch.setattr(shared_auth, "load_shared_auth", lambda: auth)

    app = FastAPI()
    app.add_middleware(shared_auth.SharedAuthMiddleware)

    @app.get("/api/v2/identity")
    def identity(request: Request):
        return {"id": request.state.user_id, "username": request.state.username, "role": request.state.current_user.role}

    client = TestClient(app)
    client.cookies.set(auth.COOKIE_NAME, auth.create_user_session(user.id))
    response = client.get("/api/v2/identity", headers={"X-User-Id": "admin"})
    assert response.status_code == 200
    assert response.json() == {"id": user.id, "username": "alice", "role": "user"}


def test_ordinary_user_cannot_read_or_change_global_llm_settings():
    from types import SimpleNamespace
    from api.endpoints_v2 import settings_llm_get, settings_llm_update

    request = SimpleNamespace(state=SimpleNamespace(
        current_user=SimpleNamespace(role="user")
    ))
    for operation in (
        lambda: settings_llm_get(request),
        lambda: settings_llm_update({"fields": {}}, request),
    ):
        try:
            operation()
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 403
        else:
            raise AssertionError("普通用户不应访问全局模型配置")
    from fastapi import HTTPException
    from api.endpoints_v2 import settings_llm_list_models, settings_llm_test_connection

    for operation in (settings_llm_list_models, settings_llm_test_connection):
        try:
            operation({}, request)
        except HTTPException as exc:
            assert exc.status_code == 403
        else:
            raise AssertionError("普通用户不应调用全局模型配置辅助接口")


def test_missing_principal_is_denied_even_without_authentication_middleware():
    from fastapi import HTTPException
    from types import SimpleNamespace
    from api.endpoints_v2 import (
        settings_llm_get, settings_llm_list_models,
        settings_llm_test_connection, settings_llm_update,
    )
    request = SimpleNamespace(state=SimpleNamespace(current_user=None, user_id="self-declared"))
    for operation in (
        lambda: settings_llm_get(request),
        lambda: settings_llm_update({"fields": {}}, request),
        lambda: settings_llm_list_models({}, request),
        lambda: settings_llm_test_connection({}, request),
    ):
        try:
            operation()
        except HTTPException as exc:
            assert exc.status_code == 401
            assert exc.detail == "请先登录后访问全局模型配置"
        else:
            raise AssertionError("缺少已认证身份时全局配置必须默认拒绝")


def test_disabled_auth_cannot_be_used_to_reach_global_settings_without_principal(monkeypatch):
    from api.endpoints_v2 import router

    monkeypatch.setattr(shared_auth, "is_auth_enabled", lambda: False)
    app = FastAPI()
    app.include_router(router, prefix="/api/v2")
    app.add_middleware(shared_auth.SharedAuthMiddleware)
    client = TestClient(app)
    for method, path in (
        ("GET", "/api/v2/settings/llm"),
        ("POST", "/api/v2/settings/llm"),
        ("POST", "/api/v2/settings/llm/models"),
        ("POST", "/api/v2/settings/llm/test"),
    ):
        response = client.request(method, path, json={}, headers={"X-User-Id": "superadmin"})
        assert response.status_code == 401, response.text


def test_authenticated_user_cannot_spoof_backtest_owner_in_payload():
    from api.endpoints_v2 import _check_resource_owner

    request = SimpleNamespace(state=SimpleNamespace(user_id="real-user"))
    with __import__("pytest").raises(HTTPException) as caught:
        _check_resource_owner(request, "api_test_user", "api_test_user")
    assert caught.value.status_code == 403


def test_hyperopt_uses_real_session_identity_not_frontend_default(monkeypatch):
    from api import endpoints_v2 as api

    def fake_limit(request, key):
        return None

    async def fake_to_thread(func, **kwargs):
        captured.update(kwargs)
        return {"run_id": 1}

    captured = {}
    monkeypatch.setattr(api, "_require_rate_limit", fake_limit)
    monkeypatch.setattr(api.asyncio, "to_thread", fake_to_thread)
    monkeypatch.setattr(api.be, "get_strategy", lambda sid: {"id": sid, "user_id": "real-user"})
    monkeypatch.setattr(api.audit, "record", lambda **kwargs: None)
    request = SimpleNamespace(state=SimpleNamespace(user_id="real-user", current_user=SimpleNamespace(id="real-user")))
    import asyncio
    result = asyncio.run(api.run_hyperopt(
        {"user_id": "api_test_user", "strategy_id": 1, "symbol": "600519"}, request
    ))
    assert result == {"run_id": 1}
    assert captured["user_id"] == "real-user"


def test_auth_enabled_session_creates_real_owned_strategy_and_blocks_spoofing(monkeypatch):
    from api import endpoints_v2 as api
    from modules import backtest_engine as be

    request = SimpleNamespace(
        state=SimpleNamespace(
            user_id="real-user", current_user=SimpleNamespace(id="real-user"),
        ),
        # ★ Round 17：compile 端点新增限流（_require_rate_limit→get_client_ip
        #   读 request.client.host）；SimpleNamespace 假 request 补 client 兜底。
        client=SimpleNamespace(host="testclient"),
        headers={},
    )
    made = api.create_backtest_strategy(
        {"user_id": "api_test_user", "name": "QA", "natural_language": "收盘价上穿 20 日均线"}, request,
    )
    sid = made["strategy_id"]
    try:
        assert be.get_strategy(sid)["user_id"] == "real-user"
        async def fake_to_thread(func, *args, **kwargs):
            captured_compile.update(kwargs)
            return {"strategy_id": sid, "mocked": False}

        captured_compile = {}
        monkeypatch.setattr(api.asyncio, "to_thread", fake_to_thread)
        # 限流打桩：本测试验证归属/身份语义，不限流
        monkeypatch.setattr(api, "_require_rate_limit", lambda *a, **k: None)
        import asyncio
        compiled = asyncio.run(api.compile_backtest_strategy(sid, {"user_id": "api_test_user"}, request))
        assert compiled["mocked"] is False
        assert captured_compile["user_id"] == "real-user"
        with __import__("pytest").raises(HTTPException) as caught:
            api._session_user_id(request, "another-user")
        assert caught.value.status_code == 403
    finally:
        be.delete_strategy(sid)


def test_disabled_auth_does_not_invent_an_authenticated_principal(monkeypatch):
    monkeypatch.setattr(shared_auth, "is_auth_enabled", lambda: False)
    app = FastAPI()
    app.add_middleware(shared_auth.SharedAuthMiddleware)

    @app.get("/api/v2/identity")
    def identity(request: Request):
        return {
            "principal": getattr(request.state, "current_user", None),
            "legacyUserId": request.state.user_id,
        }

    response = TestClient(app).get("/api/v2/identity", headers={"X-User-Id": "legacy"})
    assert response.json() == {"principal": None, "legacyUserId": "legacy"}

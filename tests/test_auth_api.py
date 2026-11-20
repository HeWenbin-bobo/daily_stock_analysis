# -*- coding: utf-8 -*-
"""Integration tests for multi-user authentication and session protection."""
import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import Request as StarletteRequest
from fastapi.responses import Response

import src.auth as auth
from api.middlewares.auth import AuthMiddleware
from api.v1.endpoints import auth as auth_endpoint
from src.config import Config


class AuthApiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        os.environ["DATABASE_PATH"] = str(self.data_dir / "test.db")
        Config.reset_instance()
        self.auth_patcher = patch.object(auth, "_is_auth_enabled_from_env", return_value=True)
        self.data_dir_patcher = patch.object(auth, "_get_data_dir", return_value=self.data_dir)
        self.auth_patcher.start()
        self.data_dir_patcher.start()
        auth.refresh_auth_state()

    def tearDown(self) -> None:
        self.auth_patcher.stop()
        self.data_dir_patcher.stop()
        Config.reset_instance()
        os.environ.pop("DATABASE_PATH", None)
        self.temp_dir.cleanup()

    @staticmethod
    def _request(cookies=None):
        return SimpleNamespace(
            headers={}, url=SimpleNamespace(scheme="http"),
            cookies=cookies or {}, client=SimpleNamespace(host="127.0.0.1"),
        )

    @staticmethod
    def _login_request(password, confirm=None):
        challenge = auth.get_captcha_service().issue_for_test("login", "A2B3C")
        return auth_endpoint.LoginRequest(
            username="admin", password=password, passwordConfirm=confirm,
            captchaId=challenge.id, captchaAnswer="A2B3C",
        )

    def test_first_login_creates_superadmin_and_session(self):
        response = asyncio.run(auth_endpoint.auth_login(
            self._request(), self._login_request("password123", "password123")
        ))
        self.assertEqual(response.status_code, 200)
        self.assertIn("dsa_session=", response.headers["set-cookie"])
        self.assertEqual(auth.get_auth_service().list_users()[0].role, "superadmin")

    def test_login_requires_captcha_and_correct_password(self):
        response = asyncio.run(auth_endpoint.auth_login(
            self._request(), self._login_request("password123", "password123")
        ))
        self.assertEqual(response.status_code, 200)
        response = asyncio.run(auth_endpoint.auth_login(
            self._request(), auth_endpoint.LoginRequest(username="admin", password="wrong")
        ))
        self.assertEqual(response.status_code, 400)
        response = asyncio.run(auth_endpoint.auth_login(
            self._request(), self._login_request("wrong")
        ))
        self.assertEqual(response.status_code, 401)

    def test_logout_revokes_current_session_only(self):
        response = asyncio.run(auth_endpoint.auth_login(
            self._request(), self._login_request("password123", "password123")
        ))
        token = response.headers["set-cookie"].split("dsa_session=", 1)[1].split(";", 1)[0]
        admin = auth.get_auth_service().list_users()[0]
        alice = auth.get_auth_service().create_user(admin.id, "alice", "password123")
        other = auth.create_user_session(alice.id)
        self.assertEqual(asyncio.run(auth_endpoint.auth_logout(self._request({auth.COOKIE_NAME: token}))).status_code, 204)
        self.assertFalse(auth.verify_session(token))
        self.assertTrue(auth.verify_session(other))

    def test_change_password_requires_session_and_correct_current_password(self):
        admin = auth.get_auth_service().ensure_superadmin("admin", "old-password")
        missing = asyncio.run(auth_endpoint.auth_change_password(
            self._request(), auth_endpoint.ChangePasswordRequest(
                currentPassword="old-password", newPassword="new-password", newPasswordConfirm="new-password"
            )
        ))
        self.assertEqual(missing.status_code, 401)
        response = asyncio.run(auth_endpoint.auth_change_password(
            self._request({auth.COOKIE_NAME: auth.create_user_session(admin.id)}),
            auth_endpoint.ChangePasswordRequest(
                currentPassword="old-password", newPassword="new-password", newPasswordConfirm="new-password"
            )
        ))
        self.assertEqual(response.status_code, 204)
        self.assertIsNotNone(auth.authenticate_user("admin", "new-password"))

    def test_protected_api_returns_401_without_session(self):
        request = self._scope_request()
        middleware = AuthMiddleware(app=MagicMock())
        with patch("api.middlewares.auth.is_auth_enabled", return_value=True):
            response = asyncio.run(middleware.dispatch(request, AsyncMock(return_value=Response(status_code=200))))
        self.assertEqual(response.status_code, 401)

    def test_protected_api_uses_real_principal(self):
        admin = auth.get_auth_service().ensure_superadmin("admin", "password123")
        request = self._scope_request(cookie=auth.create_user_session(admin.id))
        middleware = AuthMiddleware(app=MagicMock())
        call_next = AsyncMock(return_value=Response(status_code=200))
        with patch("api.middlewares.auth.is_auth_enabled", return_value=True):
            response = asyncio.run(middleware.dispatch(request, call_next))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(request.state.user_id, admin.id)
        self.assertEqual(request.state.current_user.role, "superadmin")
        call_next.assert_awaited_once()

    def test_global_auth_cannot_be_disabled_by_normal_user(self):
        admin = auth.get_auth_service().ensure_superadmin("admin", "password123")
        user = auth.get_auth_service().create_user(admin.id, "alice", "password123")
        response = asyncio.run(auth_endpoint.auth_update_settings(
            self._request({auth.COOKIE_NAME: auth.create_user_session(user.id)}),
            auth_endpoint.AuthSettingsRequest(authEnabled=False),
        ))
        self.assertEqual(response.status_code, 403)

    @staticmethod
    def _scope_request(cookie=""):
        headers = [(b"cookie", f"dsa_session={cookie}".encode())] if cookie else []
        return StarletteRequest({
            "type": "http", "method": "GET", "path": "/api/v1/system/config",
            "headers": headers, "query_string": b"", "scheme": "http",
            "client": ("127.0.0.1", 1234), "server": ("testserver", 80), "root_path": "",
        })


if __name__ == "__main__":
    unittest.main()

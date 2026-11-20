# -*- coding: utf-8 -*-
"""Auth setup status and current-user role contract."""
import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from starlette.requests import Request

import src.auth as auth
from api.v1.endpoints.auth import auth_status


def _request(cookies=None):
    headers = []
    if cookies:
        headers.append((b"cookie", "; ".join(f"{k}={v}" for k, v in cookies.items()).encode()))
    return Request({
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "GET", "scheme": "http", "path": "/api/v1/auth/status",
        "raw_path": b"/api/v1/auth/status", "query_string": b"",
        "headers": headers, "client": ("127.0.0.1", 12345), "server": ("testserver", 80),
    })


class AuthStatusSetupStateTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self._data_dir_patcher = patch.object(auth, "_get_data_dir", return_value=self.data_dir)
        self._data_dir_patcher.start()
        self._enabled_patcher = patch.object(auth, "_is_auth_enabled_from_env", return_value=True)
        self._enabled_patcher.start()
        auth.refresh_auth_state()

    def tearDown(self):
        self._enabled_patcher.stop()
        self._data_dir_patcher.stop()
        self.temp_dir.cleanup()

    def test_empty_account_store_requires_bootstrap(self):
        data = asyncio.run(auth_status(_request()))
        self.assertEqual(data["setupState"], "setup_required")
        self.assertFalse(data["loggedIn"])
        self.assertIsNone(data["currentUser"])
        self.assertFalse(data["registrationEnabled"])

    def test_existing_admin_enables_login_without_public_registration(self):
        auth.get_auth_service().ensure_superadmin("admin", "password123")
        data = asyncio.run(auth_status(_request()))
        self.assertEqual(data["setupState"], "enabled")
        self.assertTrue(data["passwordSet"])
        self.assertFalse(data["loggedIn"])
        self.assertFalse(data["registrationEnabled"])

    def test_status_exposes_real_normal_user_role(self):
        admin = auth.get_auth_service().ensure_superadmin("admin", "password123")
        user = auth.get_auth_service().create_user(admin.id, "alice", "password123")
        data = asyncio.run(auth_status(_request({auth.COOKIE_NAME: auth.create_user_session(user.id)})))
        self.assertTrue(data["loggedIn"])
        self.assertEqual(data["currentUser"]["role"], "user")
        self.assertEqual(data["currentUser"]["username"], "alice")

    def test_legacy_password_retained_when_auth_explicitly_disabled(self):
        auth.set_initial_password("password123")
        with patch("src.auth.is_auth_enabled", return_value=False):
            data = asyncio.run(auth_status(_request()))
        self.assertEqual(data["setupState"], "password_retained")
        self.assertFalse(data["loggedIn"])


if __name__ == "__main__":
    unittest.main()

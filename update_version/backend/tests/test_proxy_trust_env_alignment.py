# -*- coding: utf-8 -*-
"""扩展应用的限流必须认主应用那套 ``TRUST_X_FORWARDED_FOR``。

主应用与文档统一使用 ``TRUST_X_FORWARDED_FOR``（见 .env.example 与
src/auth.py），扩展的 ``core/ratelimit.py`` 却只读 ``TRUST_PROXY``。

后果：用户照文档在反向代理后部署、设 ``TRUST_X_FORWARDED_FOR=true`` 之后，
**扩展应用的限流仍把所有人当成代理自己的 IP**——整个站共享一个限流桶，
正常使用会互相拖累，而用户以为自己已经配好了。

Run: ``python -m pytest update_version/backend/tests/test_proxy_trust_env_alignment.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

from core import ratelimit as rl


class _Req:
    class client:
        host = "10.0.0.9"          # 反代自身地址

    class headers:
        @staticmethod
        def get(name, default=None):
            return "203.0.113.7, 198.51.100.4" if name == "X-Forwarded-For" else default

    class url:
        scheme = "http"


def test_trust_x_forwarded_for_enables_xff(monkeypatch):
    """.env.example 里写的是 TRUST_X_FORWARDED_FOR —— 扩展必须认它。"""
    monkeypatch.delenv("TRUST_PROXY", raising=False)
    monkeypatch.setenv("TRUST_X_FORWARDED_FOR", "true")
    # 最右值是最近一跳；沿用主应用语义
    assert rl.get_client_ip(_Req()) == "198.51.100.4"


def test_trust_proxy_still_works_for_backcompat(monkeypatch):
    monkeypatch.delenv("TRUST_X_FORWARDED_FOR", raising=False)
    monkeypatch.setenv("TRUST_PROXY", "1")
    assert rl.get_client_ip(_Req()) == "198.51.100.4"


def test_neither_set_uses_peer_ip(monkeypatch):
    monkeypatch.delenv("TRUST_PROXY", raising=False)
    monkeypatch.delenv("TRUST_X_FORWARDED_FOR", raising=False)
    assert rl.get_client_ip(_Req()) == "10.0.0.9"


def test_false_values_do_not_trust_xff(monkeypatch):
    monkeypatch.delenv("TRUST_PROXY", raising=False)
    monkeypatch.setenv("TRUST_X_FORWARDED_FOR", "false")
    assert rl.get_client_ip(_Req()) == "10.0.0.9"

# -*- coding: utf-8 -*-
"""邮件通道的 SMTP host 也必须挡住内网，且覆盖 IPv6/域名解析。

原实现是**硬编码前缀**匹配：

    host in ("localhost","127.0.0.1","0.0.0.0","::1") or host.startswith(("10.","192.168.",...))

漏掉的写法（都能绕过）：
  * ``127.0.0.2``、``127.1``（回环段不止 .0.1）
  * ``[fd00::1]`` / ``fe80::1``（IPv6 私网/链路本地）
  * ``0x7f.0.0.1`` 这类变形
  * 域名解析到内网（``localhost.localdomain``、内网 DNS 记录、DNS rebinding）

修复方向：复用已存在的 ``_is_private_ip`` 与 DNS 解析校验，而不是维护前缀表。

Run: ``python -m pytest update_version/backend/tests/test_email_smtp_ssrf.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

from core import notifier as nf


def _target(host: str, port: int = 25) -> str:
    # IPv6 字面量必须用方括号，否则 host:port 有歧义
    h = host if host.startswith("[") or ":" not in host else f"[{host}]"
    return f"{h}:{port}:u:p:to@example.com"


@pytest.mark.parametrize("host", [
    "127.0.0.2", "0.0.0.0", "localhost",
    "[fd00::1]", "[fe80::1]",
    "169.254.169.254", "192.168.1.5", "10.0.0.1",
])
def test_email_rejects_internal_smtp_host(host):
    r = nf._send_email(_target(host), "t", "c")
    assert r.success is False, f"{host} 不应被允许"
    assert "不允许" in (r.error_message or "") or "内网" in (r.error_message or ""), r.error_message


def test_email_rejects_ipv6_private_without_brackets():
    """不带方括号的 IPv6 是歧义输入，必须被拒绝（不能当成合法 host:port）。"""
    r = nf._send_email("fd00::1:25:u:p:to@example.com", "t", "c")
    assert r.success is False, r


def test_email_rejects_domain_resolving_to_internal(monkeypatch):
    import socket as _s

    real = _s.getaddrinfo

    def fake(host, port, family=0, *a, **kw):
        if host == "internal.example.test":
            return [(_s.AF_INET, _s.SOCK_STREAM, 0, "", ("10.1.2.3", 0))]
        return real(host, port, family, *a, **kw)

    monkeypatch.setattr(_s, "getaddrinfo", fake)
    r = nf._send_email(_target("internal.example.test"), "t", "c")
    assert r.success is False, "解析到内网的域名不应被允许"

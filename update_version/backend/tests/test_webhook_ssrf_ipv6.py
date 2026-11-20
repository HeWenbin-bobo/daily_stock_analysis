# -*- coding: utf-8 -*-
"""webhook SSRF 校验必须覆盖 IPv6，且不能只挡「全部解析结果是私网」。

实测两个缺口：

1. ``socket.getaddrinfo(host, None, socket.AF_INET)`` 只看 IPv4。一个只解析到
   IPv6 内网地址（``::1`` / ``fd00::``）的域名能通过校验，而请求会真的打到它。
2. 校验与请求是**两次独立 DNS 解析**。攻击者控制的域名可以先返回公网 IP
   通过校验，再在真正发请求时返回内网 IP（DNS rebinding）。

这里固定「解析结果里出现私网就拒绝」的语义与 IPv6 覆盖；
rebinding 的根治（解析一次、按 IP 直连）另见 sentinel 说明。

Run: ``python -m pytest update_version/backend/tests/test_webhook_ssrf_ipv6.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

from core import notifier as nf


def _patch_dns(monkeypatch, mapping):
    import socket as _s

    real = _s.getaddrinfo

    def fake(host, port, family=0, *a, **kw):
        if host in mapping:
            infos = []
            for ip in mapping[host]:
                fam = _s.AF_INET6 if ":" in ip else _s.AF_INET
                infos.append((fam, _s.SOCK_STREAM, 0, "", (ip, 0, 0, 0) if fam == _s.AF_INET6 else (ip, 0)))
            return infos
        return real(host, port, family, *a, **kw)

    monkeypatch.setattr(_s, "getaddrinfo", fake)


def test_ipv6_loopback_literal_is_rejected():
    with pytest.raises(ValueError, match="内网|回环"):
        nf._validate_webhook_url("https://[::1]/hook")


def test_ipv6_unique_local_literal_is_rejected():
    with pytest.raises(ValueError, match="内网|回环"):
        nf._validate_webhook_url("https://[fd00::1]/hook")


@pytest.mark.parametrize("ip", ["100.64.0.1", "100.127.255.254", "169.254.169.254"])
def test_cgnat_and_linklocal_literals_are_rejected(ip):
    """CGNAT 100.64/10 与链路本地，is_private 不含但不可全局路由，云内网常用 → 必须拦。"""
    with pytest.raises(ValueError, match="内网|回环"):
        nf._validate_webhook_url(f"https://{ip}/hook")


@pytest.mark.parametrize("ip", ["8.8.8.8", "1.1.1.1"])
def test_public_ip_literals_still_allowed(ip):
    """公网 IP 字面量不受影响（is_global=True）。"""
    pinned = nf._validate_webhook_url(f"https://{ip}/hook")
    assert pinned == ip


def test_domain_resolving_only_to_ipv6_private_is_rejected(monkeypatch):
    _patch_dns(monkeypatch, {"evil.test": ["fd00::1"]})
    with pytest.raises(ValueError, match="内网|回环"):
        nf._validate_webhook_url("https://evil.test/hook")


def test_domain_with_any_private_result_is_rejected(monkeypatch):
    """混合解析：只要出现内网地址就拒绝。

    原实现要求「所有结果都是私网」才拒，于是
    ``[公网, 169.254.169.254]`` 这种记录能通过校验，
    而客户端是否选中内网那条不可控。
    """
    _patch_dns(monkeypatch, {"mixed.test": ["93.184.216.34", "127.0.0.1"]})
    with pytest.raises(ValueError, match="内网|回环"):
        nf._validate_webhook_url("https://mixed.test/hook")


def test_public_domain_is_allowed(monkeypatch):
    _patch_dns(monkeypatch, {"ok.test": ["93.184.216.34"]})
    nf._validate_webhook_url("https://ok.test/hook")   # 不抛


def test_validate_returns_pinned_ip_for_domain(monkeypatch):
    """校验要返回可固定连接的 IP —— 否则发送阶段会二次解析。"""
    _patch_dns(monkeypatch, {"ok.test": ["93.184.216.34"]})
    assert nf._validate_webhook_url("https://ok.test/hook") == "93.184.216.34"


def test_validate_returns_literal_ip_unchanged():
    assert nf._validate_webhook_url("https://93.184.216.34/hook") == "93.184.216.34"


def test_send_uses_pinned_ip(monkeypatch):
    """发送时必须把校验得到的 IP 传给 opener。

    这是 DNS rebinding 的实际防线：校验时解析一次，请求时不再解析。
    """
    captured = {}

    class _Resp:
        status = 200
        def read(self): return b'{"errcode": 0}'
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_open(req, *, timeout=15, pinned_ip=None):
        captured["pinned_ip"] = pinned_ip
        return _Resp()

    monkeypatch.setattr(nf, "_urlopen_no_redirect", fake_open)
    monkeypatch.setattr(nf, "_validate_webhook_url", lambda url: "203.0.113.9")

    r = nf._send_wechat_work("https://hooks.example.test/x", "t", "c")
    assert r.success is True, r
    assert captured["pinned_ip"] == "203.0.113.9", captured

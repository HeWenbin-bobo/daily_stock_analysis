# -*- coding: utf-8 -*-
"""Round 18：`/settings/llm/*` 的 SSRF 防护必须挡住内网 base_url（含域名解析绕过）。

`_reject_ssrf_host` 旧实现只对 **IP 字面量**查 3 个硬编码网段，于是——

* 域名直接放行（`except ValueError: return`）：
  ``http://169.254.169.254.nip.io`` 这类「域名解析到内网」完全绕过；
* IP 字面量 ``10.0.0.5`` / ``192.168.1.1`` / ``127.0.0.1`` 不在那 3 个网段 → 也放行。

修复：IP 字面量统一走 ``_is_private_ip``，域名做 DNS 解析、任一结果私网即拒。

Run: ``python -m pytest update_version/backend/tests/test_llm_base_url_ssrf.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest
from fastapi import HTTPException

from api.endpoints_v2 import _reject_ssrf_host


@pytest.mark.parametrize("url", [
    "http://169.254.169.254/latest",      # 云元数据 link-local
    "http://100.64.0.1/v1",                # CGNAT 云内网
    "http://100.127.255.254/v1",           # CGNAT 边界
    "http://[fd00:ec2::254]/latest",       # AWS metadata IPv6
    "http://224.0.0.1/v1",                 # 组播
    "http://240.0.0.1/v1",                 # 保留段
])
def test_metadata_and_reserved_rejected(url):
    """云元数据 / CGNAT / 保留 / 组播 —— 不可能是合法 LLM 端点，必须拒。"""
    with pytest.raises(HTTPException) as ei:
        _reject_ssrf_host(url)
    assert ei.value.status_code == 400


@pytest.mark.parametrize("url", [
    "https://api.openai.com/v1",
    "https://api.deepseek.com/v1",
    "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "http://10.0.0.5:11434/v1",            # RFC1918 内网 LLM（合法部署）
    "http://192.168.1.100:11434/v1",       # RFC1918 Ollama（合法）
    "http://172.16.0.9:8080/v1",           # RFC1918（合法）
    "http://127.0.0.1:15721/v1",           # cc-switch 本地代理（文档支持）
    "http://[fd00::1]:11434/v1",           # ULA 内网 LLM（非 metadata，合法）
])
def test_public_and_local_llm_endpoints_allowed(url):
    """公网 LLM + RFC1918/回环/ULA 本地代理 —— 文档支持的功能，放行。"""
    _reject_ssrf_host(url)  # 不抛即通过


def test_localhost_domain_allowed():
    """localhost 解析到回环 —— 本地代理是合法功能，放行。"""
    _reject_ssrf_host("http://localhost:11434/v1")


def test_domain_resolving_to_metadata_rejected(monkeypatch):
    """域名解析到云元数据（nip.io 风格）→ 拒。"""
    import socket as _s
    real = _s.getaddrinfo

    def fake(host, port, family=0, *a, **kw):
        if host == "evil.example.com":
            return [(_s.AF_INET, _s.SOCK_STREAM, 0, "", ("169.254.169.254", 0))]
        return real(host, port, family, *a, **kw)

    monkeypatch.setattr(_s, "getaddrinfo", fake)
    with pytest.raises(HTTPException):
        _reject_ssrf_host("http://evil.example.com/latest")


def test_domain_resolving_to_rfc1918_allowed(monkeypatch):
    """域名解析到 RFC1918（如 host.docker.internal）→ 本地代理合法，放行。"""
    import socket as _s
    real = _s.getaddrinfo

    def fake(host, port, family=0, *a, **kw):
        if host == "host.docker.internal":
            return [(_s.AF_INET, _s.SOCK_STREAM, 0, "", ("192.168.65.254", 0))]
        return real(host, port, family, *a, **kw)

    monkeypatch.setattr(_s, "getaddrinfo", fake)
    _reject_ssrf_host("http://host.docker.internal:15721/v1")  # 不抛即通过


def test_domain_mixed_public_metadata_rejected(monkeypatch):
    """公网 A + 云元数据 AAAA 混合解析 → 任一命中即拒（不能只查第一条）。"""
    import socket as _s
    real = _s.getaddrinfo

    def fake(host, port, family=0, *a, **kw):
        if host == "mixed.example.com":
            return [
                (_s.AF_INET, _s.SOCK_STREAM, 0, "", ("93.184.216.34", 0)),
                (_s.AF_INET6, _s.SOCK_STREAM, 0, "", ("fd00:ec2::254", 0, 0, 0)),
            ]
        return real(host, port, family, *a, **kw)

    monkeypatch.setattr(_s, "getaddrinfo", fake)
    with pytest.raises(HTTPException):
        _reject_ssrf_host("http://mixed.example.com/v1")


def test_unresolvable_domain_allowed_failsoft(monkeypatch):
    """解析失败不据此拒绝（离线/内部 DNS），交给后续连接失败处理。"""
    import socket as _s
    real = _s.getaddrinfo

    def fake(host, port, family=0, *a, **kw):
        raise _s.gaierror("mock no resolution")

    monkeypatch.setattr(_s, "getaddrinfo", fake)
    _reject_ssrf_host("http://nonexistent.invalid/v1")  # 不抛即通过


def test_metadata_hostname_blocked():
    with pytest.raises(HTTPException):
        _reject_ssrf_host("http://metadata.google.internal/latest")


def test_scheme_must_be_http():
    with pytest.raises(HTTPException):
        _reject_ssrf_host("file:///etc/passwd")

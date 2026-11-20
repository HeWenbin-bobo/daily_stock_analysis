# -*- coding: utf-8 -*-
"""Upstream errors must never carry credentials into logs or HTTP responses.

Finnhub takes its API key as a **query parameter** (``?token=...``). Python's
urllib/requests exceptions embed the full prepared URL, so a naive
``str(exc)`` leaks the key into:

  * ``logging.warning("... failed: %s", exc)``    -> log files
  * ``/api/v2/data/health`` ``last_error``        -> any authenticated caller
  * technical endpoints ``mock_reason``           -> any authenticated caller
  * HTTPException detail strings                  -> any caller

The fix classifies the failure into a small enum plus a redacted host, and the
redaction also scrubs any credential-looking query parameter defensively.

Run: ``python -m pytest update_version/backend/tests/test_error_redaction.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

from core import data_source as ds


@pytest.mark.parametrize("raw,expected", [
    (TimeoutError("timed out after 15s"), "timeout"),
    ("HTTP Error 401: Unauthorized", "http_401"),
    ("HTTP Error 429: Too Many Requests", "http_429"),
    ("HTTP Error 500: Server Error", "http_500"),
    ("<urlopen error [Errno -2] Name or service not known>", "dns"),
    ("[Errno 111] Connection refused", "connection"),
    ("('Connection aborted.', RemoteDisconnected('Remote end closed connection'))", "connection"),
    ("Expecting value: line 1 column 1 (char 0)", "bad_payload"),
    ("abandoned upstream calls still running (limit 32)", "ceiling"),
    ("something weird happened", "unknown"),
])
def test_error_classification(raw, expected):
    assert ds._classify_exc(raw) == expected


def test_api_key_in_url_is_scrubbed():
    raw = ("HTTP Error 401: Unauthorized "
           "https://finnhub.io/api/v1/stock/candle?symbol=AAPL&token=sk_live_SECRET123")
    out = ds._redact_secrets(raw)
    assert "SECRET123" not in out
    assert "token=" in out        # 保留字段名，便于排障
    assert "***" in out


def test_other_credential_params_are_scrubbed():
    for key in ("api_key", "apikey", "access_token", "sendkey", "key", "secret", "password"):
        raw = f"https://example.com/x?{key}=topsecret&symbol=AAPL"
        out = ds._redact_secrets(raw)
        assert "topsecret" not in out, (key, out)


def test_safe_url_keeps_meaningful_query():
    raw = "https://example.com/x?symbol=AAPL&resolution=D&token=abc"
    out = ds._redact_secrets(raw)
    assert "symbol=AAPL" in out
    assert "abc" not in out.split("token=")[1][:6]


def test_record_source_error_stores_only_sanitized_text():
    ds._clear_source_error()
    ds._record_source_error(
        "finnhub: HTTP Error 401 https://finnhub.io/api/v1/stock/candle?token=sk_live_LEAK"
    )
    stored = ds.last_source_error()
    assert "sk_live_LEAK" not in stored, stored


def test_fetch_kline_reason_has_no_credential(monkeypatch):
    """端到端：适配器抛带凭据 URL 的异常，最终 reason 里不能出现该凭据。"""
    monkeypatch.setenv("FINNHUB_API_KEY", "sk_live_ENDPOINT_LEAK")
    ds._clear_source_error()

    class Leaky(ds.DataSourceAdapter):
        def __init__(self):
            super().__init__("finnhub")

        def is_configured(self):
            return True

        def fetch_quote(self, code):
            raise RuntimeError(
                "HTTP Error 401 https://finnhub.io/api/v1/stock/candle"
                "?symbol=AAPL&token=sk_live_ENDPOINT_LEAK"
            )

        def fetch_kline(self, code, period="daily", days=120):
            raise RuntimeError(
                "HTTP Error 401 https://finnhub.io/api/v1/stock/candle"
                "?symbol=AAPL&token=sk_live_ENDPOINT_LEAK"
            )

    monkeypatch.setattr(ds, "_get_adapter", lambda name: Leaky() if name == "finnhub" else None)
    bars = ds.fetch_kline_with_fallback("AAPL", days=30)
    reason = getattr(bars, "degrade_reason", "") or ds.last_source_error()
    assert "sk_live_ENDPOINT_LEAK" not in reason, reason


def test_safe_error_text_is_what_endpoints_return():
    """端点统一走 safe_error_text：对外只回类别，不回原始文本。"""
    exc = RuntimeError(
        "HTTP Error 401 https://finnhub.io/api/v1/stock/candle?token=sk_live_RESPONSE_LEAK"
    )
    text = ds.safe_error_text(exc)
    assert "sk_live_RESPONSE_LEAK" not in text
    assert text == "http_401"


def test_safe_error_text_survives_non_standard_exceptions():
    for exc in (ValueError("bad input"), KeyError("missing"), None, object()):
        out = ds.safe_error_text(exc)
        assert isinstance(out, str) and out

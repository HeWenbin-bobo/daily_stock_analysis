# -*- coding: utf-8 -*-
"""An empty body must not launch a full four-list analysis.

Observed: ``POST /api/v2/hot-analysis/run`` with ``{}`` was accepted, filled in
every default (``hot_list_n=200``, ``rounds=3``) and started scraping four
rankings plus multi-round LLM calls. A typo'd client or a stray probe could
burn minutes of upstream quota per request, and the caller gets no immediate
feedback that their payload was meaningless.

The run-sync endpoints now require an explicit ``stock_list``-bearing intent:
either ``hot_list_n``/``rounds`` explicitly present, or a non-empty
``stock_list``. Anything else is a 400 before any network work starts.

Run: ``python -m pytest update_version/backend/tests/test_run_request_guard.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest
from fastapi import HTTPException

from api import endpoints_hot as hot


def test_empty_payload_is_rejected_before_work():
    with pytest.raises(HTTPException) as caught:
        hot._require_run_intent({})
    assert caught.value.status_code == 400
    detail = str(caught.value.detail)
    assert "hot_list_n" in detail or "股票" in detail


def test_payload_with_hot_list_n_is_accepted():
    hot._require_run_intent({"hot_list_n": 50})


def test_payload_with_rounds_is_accepted():
    hot._require_run_intent({"rounds": 1})


def test_payload_with_stock_list_is_accepted():
    hot._require_run_intent({"stock_list": ["600519"]})


def test_empty_stock_list_alone_is_rejected():
    with pytest.raises(HTTPException):
        hot._require_run_intent({"stock_list": []})


def test_unrelated_keys_do_not_count_as_intent():
    """只传 UI 噪音字段（如 simple_report）不构成"要跑分析"的意图。"""
    with pytest.raises(HTTPException):
        hot._require_run_intent({"simple_report": True, "inter_round_sleep": 0.6})

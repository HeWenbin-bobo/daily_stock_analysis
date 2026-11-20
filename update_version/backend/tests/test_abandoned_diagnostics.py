# -*- coding: utf-8 -*-
"""放弃线程上限（32）是保护而非缺陷，但缺诊断。

到达上限后所有上游调用都被跳过，降级原因是笼统的
``32 abandoned upstream calls still running (limit 32)`` ——
运维只知道"满了"，不知道**是谁占着**。

这个上限本身不能随便调高（它防的是 fd 被打穿），要做的是让它**可诊断**：
按 label 聚合，看清是哪条链路在拖。

Run: ``python -m pytest update_version/backend/tests/test_abandoned_diagnostics.py``
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

from core import data_source as ds


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.setattr(ds, "_abandoned", [])
    yield
    for t in list(ds._abandoned):
        # 让测试里的假线程可被回收
        pass
    ds._abandoned[:] = []


def _hang(seconds: float = 5.0):
    def _fn():
        time.sleep(seconds)
        return "done"
    return _fn


def _abandon(label: str) -> None:
    """触发一次超时放弃；TimeoutError 是**预期**结果。"""
    with pytest.raises(TimeoutError):
        ds.call_with_timeout(_hang(5), 0.01, label)


def test_abandoned_summary_groups_by_label():
    """被放弃的调用要能按 label 聚合，而不是只给一个总数。"""
    _abandon("akshare kline")
    _abandon("akshare kline")
    _abandon("baostock quote")

    summary = ds.abandoned_summary()
    assert summary["total"] == 3, summary
    assert summary["by_label"]["akshare kline"] == 2, summary
    assert summary["by_label"]["baostock quote"] == 1, summary


def test_abandoned_summary_exposes_limit_and_headroom():
    summary = ds.abandoned_summary()
    assert summary["limit"] == ds._MAX_ABANDONED_THREADS
    assert summary["headroom"] == max(0, ds._MAX_ABANDONED_THREADS - summary["total"])


def test_summary_is_empty_when_nothing_abandoned():
    summary = ds.abandoned_summary()
    assert summary["total"] == 0
    assert summary["by_label"] == {}


def test_health_report_includes_abandoned_by_label():
    _abandon("akshare daily")
    report = ds.get_health_report()
    assert report["abandoned_calls"] == 1
    assert report["abandoned_by_label"]["akshare daily"] == 1, report.get("abandoned_by_label")

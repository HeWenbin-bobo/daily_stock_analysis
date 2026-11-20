# -*- coding: utf-8 -*-
"""`last_source_error()` 是全局单值时，并发请求会互相覆盖。

场景（实测推断，非猜测）：

  * 用户 A 请求 600519 → 全源失败 → 记录 "akshare: timeout"
  * 用户 B 同时请求 000858 → 成功 → `_clear_source_error()` 清空
  * A 的响应里 `mock_reason` 变空 —— 它看到的是「没有降级原因」，
    而实际上它拿的就是 mock 数据

反过来 B 也可能读到 A 的失败原因。虽然三个消费点都优先用 mock 载荷自带的
`degrade_reason`，但这个兜底值仍是错的，且 `/data/health` 的 `last_error`
会被任意请求改写。

修复方向：改成按线程/任务隔离（contextvars），保留 `last_source_error()`
的旧签名，但语义变为「当前上下文最近一次全源失败原因」。

Run: ``python -m pytest update_version/backend/tests/test_source_error_isolation.py``
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

from core import data_source as ds


def test_error_is_isolated_between_threads():
    """两个线程各自记录，互不覆盖。"""
    started = threading.Barrier(2)
    results: dict = {}

    def worker(name: str, reason: str) -> None:
        started.wait()
        ds._record_source_error(reason)
        # 让另一个线程有机会写入
        import time
        time.sleep(0.05)
        results[name] = ds.last_source_error()

    t1 = threading.Thread(target=worker, args=("a", "akshare: timeout"))
    t2 = threading.Thread(target=worker, args=("b", "baostock: dns"))
    t1.start(); t2.start(); t1.join(); t2.join()

    assert results["a"] == "akshare: timeout", results
    assert results["b"] == "baostock: dns", results


def test_clear_only_affects_current_context():
    """一个线程 success 清空，不能清掉另一个线程的失败原因。"""
    ds._record_source_error("seed: timeout")   # 主线程上下文

    seen: dict = {}

    def other() -> None:
        ds._record_source_error("worker: connection")
        ds._clear_source_error()               # 只清 worker 自己的
        seen["worker"] = ds.last_source_error()

    t = threading.Thread(target=other)
    t.start(); t.join()

    assert seen["worker"] == "", seen
    assert ds.last_source_error() == "seed: timeout", "主线程的原因被别的线程清掉了"


def test_health_report_reports_without_crashing():
    """get_health_report 仍要能读到 last_error（同一上下文内）。"""
    ds._record_source_error("finnhub: http_401")
    report = ds.get_health_report()
    assert report["last_error"] == "finnhub: http_401"

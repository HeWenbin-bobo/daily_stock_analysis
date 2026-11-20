# -*- coding: utf-8 -*-
"""Degraded market data must not be scored as if it were real.

Observed: the 2026-11-14 review had status=degraded and every breadth field
zero (advance=0, decline=0, total=0) yet reported "弱势｜30.0/100". That number
comes from ``_compute_signals`` treating ``advance_ratio=0`` as an extremely
bearish market and subtracting 20 from the neutral 50.

Zero breadth means "we failed to fetch", not "everything fell". Scoring it
produces a confident-looking but meaningless verdict, which is worse than
saying nothing.

Run: ``python -m pytest update_version/backend/tests/test_market_review_degraded.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
ROOT = BACKEND.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import importlib.util

import pytest

# 注意：backend/ 与 update_version/ 下各有一个 `services` 包。用顶层 `services`
# 名字导入会撞车（要么拿不到 market_review_service，要么把 backend.services 顶掉，
# 连带打挂其他测试模块的 collection）。这里按文件路径单独加载，完全隔离。
_SPEC = importlib.util.spec_from_file_location(
    "v4_market_review_service", ROOT / "services" / "market_review_service.py"
)
svc = importlib.util.module_from_spec(_SPEC)
sys.modules["v4_market_review_service"] = svc
_SPEC.loader.exec_module(svc)


def _empty_breadth() -> dict:
    return {"advance": 0, "decline": 0, "flat": 0, "limit_up": 0, "limit_down": 0,
            "total": 0, "advance_ratio": 0.0, "limit_diff": 0}


def _real_breadth(adv=3000, dec=1500, total=4500) -> dict:
    return {"advance": adv, "decline": dec, "flat": total - adv - dec,
            "limit_up": 40, "limit_down": 10, "total": total,
            "advance_ratio": adv / total * 100, "limit_diff": 30}


def test_zero_breadth_is_not_scored():
    out = svc._compute_signals(_empty_breadth(), {})
    assert out.get("available") is False, f"无数据仍给出了结论: {out}"
    assert out.get("score") is None, f"无数据不应有分数: {out.get('score')}"
    assert "数据不足" in out.get("advice", "") or "数据不足" in out.get("tag", "")


def test_zero_breadth_with_indices_still_not_scored():
    """指数拿到了不代表盘面宽度拿到了；结论依赖宽度，缺了就不可下结论。"""
    out = svc._compute_signals(_empty_breadth(), {"上证指数": {"change_pct": 1.2}})
    assert out.get("available") is False


def test_real_breadth_still_scored():
    out = svc._compute_signals(_real_breadth(), {"上证指数": {"change_pct": 0.5}})
    assert out.get("available") is True
    assert isinstance(out.get("score"), (int, float))
    assert out.get("tag") in ("偏暖", "温和", "偏弱", "弱势")


def test_extreme_bearish_real_data_still_scores_low():
    """真实的全市场下跌必须仍然得到低分，不能因为这次修复被抹平。"""
    out = svc._compute_signals(_real_breadth(adv=100, dec=4400), {})
    assert out.get("available") is True
    assert out["score"] < 40


def test_degraded_summary_does_not_fake_a_verdict():
    """端到端：degraded 状态的 summary 不能出现形如 `弱势｜30.0/100` 的假结论。"""
    signals = svc._compute_signals(_empty_breadth(), {})
    summary = svc._build_summary(_empty_breadth(), signals, "degraded")
    assert "30.0/100" not in summary, summary
    assert ("数据不足" in summary) or ("degraded" in summary.lower()) or ("不可用" in summary)


def test_markdown_report_does_not_print_zero_score_for_degraded():
    """报告正文与 summary 必须一致：无数据时不能印 `0/100`。"""
    payload = {
        "review_date": "2026-11-14",
        "signals": {"available": False, "score": None, "tag": "数据不足",
                    "advice": "盘面宽度数据不可用"},
        "breadth": _empty_breadth(),
        "indices": {},
        "sectors": {},
        "warnings": [],
    }
    md = svc._render_markdown(payload)
    assert "0/100" not in md, md[:400]
    assert "数据不足" in md

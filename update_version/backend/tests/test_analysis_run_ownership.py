# -*- coding: utf-8 -*-
"""Round 17：分析记录的**写入端**也必须带归属，读/删/对比端点必须按归属收窄。

背景：隔离改造只改了读侧（``get_analysis_history``/``get_analysis_run`` 加 user_id），
但两个写入点与两个删除/对比点被漏掉——

* ``save_analysis_run`` 的两个调用点（同步 /run、async watcher）都不传 ``user_id``，
  登录用户跑的分析全部落进 ``''`` 桶，本人历史查不到（且 '' 桶被所有人共享读到）。
* ``DELETE /hot-analysis/history/{run_id}`` 无归属收窄：已知他人 run_id 即可删。
* ``POST /hot-analysis/compare`` 用 ``get_analysis_run(id)``（无 user_id）：已知 id 即可读。

Run: ``python -m pytest update_version/backend/tests/test_analysis_run_ownership.py``
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

_hist_path = BACKEND.parent / "db" / "history.py"
_spec = importlib.util.spec_from_file_location("v4_history_own", _hist_path)
hist = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hist)


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(hist, "_DB_PATH", tmp_path / "h.db")
    hist.init_db()
    return hist


def _save_run(db, uid):
    return db.save_analysis_run(
        started_at="2026-11-19T09:00:00", finished_at="2026-11-19T09:01:00",
        duration_seconds=60, status="ok", hot_lists_summary={}, hot_lists_status={},
        raw_intersection_count=1, filtered_intersection_count=1,
        analyzed_stock_count=1, passed_stock_count=1,
        hot_lists_notes={}, filter_config={}, results=[],
        user_id=uid,
    )


# ---------------------------------------------------------------------------
# 1. delete_analysis_run 按归属收窄
# ---------------------------------------------------------------------------
def test_delete_run_scoped_to_owner(db):
    rid = _save_run(db, "alice")
    assert db.delete_analysis_run(rid, user_id="bob") is False, "bob 不该能删 alice 的记录"
    # alice 本人可删
    assert db.delete_analysis_run(rid, user_id="alice") is True


def test_delete_run_none_user_id_unscoped_internal(db):
    """内部调用（None）不收窄 —— 保持旧行为，本地模式/清理任务用。"""
    rid = _save_run(db, "alice")
    assert db.delete_analysis_run(rid) is True


def test_delete_run_empty_bucket_owner(db):
    """'' 桶的记录，无会话用户（'' 身份）可删 —— 本地模式等价于旧共享语义。"""
    rid = _save_run(db, "")
    assert db.delete_analysis_run(rid, user_id="") is True


# ---------------------------------------------------------------------------
# 2. compare 用的 get_analysis_run 收窄语义已在 isolation 测试覆盖；
#    这里验证「None 不收窄、有身份收窄」的对比前置读不会读错人。
# ---------------------------------------------------------------------------
def test_compare_preread_respects_owner(db):
    r1 = _save_run(db, "alice")
    r2 = _save_run(db, "bob")
    # 有身份时：各读各的
    assert db.get_analysis_run(r1, user_id="alice") is not None
    assert db.get_analysis_run(r1, user_id="bob") is None
    assert db.get_analysis_run(r2, user_id="bob") is not None
    assert db.get_analysis_run(r2, user_id="alice") is None
    # None（无会话）全读得到 —— 本地模式
    assert db.get_analysis_run(r1, user_id=None) is not None
    assert db.get_analysis_run(r2, user_id=None) is not None


# ---------------------------------------------------------------------------
# 3. 定时任务：get/delete/run 读取都必须按归属收窄（触发他人任务 = 消耗其 LLM 额度）
# ---------------------------------------------------------------------------
def test_scheduled_task_get_scoped(db):
    tid = db.save_scheduled_task("alice任务", "0 * * * *", {}, user_id="alice")
    assert db.get_scheduled_task(tid, user_id="alice") is not None
    assert db.get_scheduled_task(tid, user_id="bob") is None, "bob 不该读到 alice 的任务"
    assert db.get_scheduled_task(tid, user_id=None) is not None, "内部/调度器不收窄"


def test_scheduled_task_delete_scoped(db):
    tid = db.save_scheduled_task("alice任务", "0 * * * *", {}, user_id="alice")
    assert db.delete_scheduled_task(tid, user_id="bob") is False, "bob 不该能删 alice 的任务"
    assert db.delete_scheduled_task(tid, user_id="alice") is True


def test_scheduled_task_empty_bucket_deletable_by_legacy(db):
    """'' 桶任务，无会话（'' 身份）可删 —— 本地模式等价旧共享语义。"""
    tid = db.save_scheduled_task("旧任务", "0 * * * *", {}, user_id="")
    assert db.delete_scheduled_task(tid, user_id="") is True

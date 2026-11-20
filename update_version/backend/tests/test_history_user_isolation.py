# -*- coding: utf-8 -*-
"""分析历史/模板/定时任务也必须按用户隔离。

容器实测：三个账号请求 ``/hot-analysis/history``，看到**完全相同**的 19 条记录。
``analysis_runs`` / ``analysis_templates`` / ``scheduled_tasks`` 都没有 ``user_id``。

分析记录里含 LLM 生成的个股建议（``analysis_results.analyses``），属于用户私有。

Run: ``python -m pytest update_version/backend/tests/test_history_user_isolation.py``
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

_hist_path = BACKEND.parent / "db" / "history.py"
_spec = importlib.util.spec_from_file_location("v4_history_iso2", _hist_path)
hist = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hist)


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(hist, "_DB_PATH", tmp_path / "h.db")
    hist.init_db()
    return hist


def _save_run(db, uid):
    db.save_analysis_run(
        started_at="2026-11-18T09:00:00", finished_at="2026-11-18T09:01:00",
        duration_seconds=60, status="ok", hot_lists_summary={}, hot_lists_status={},
        raw_intersection_count=1, filtered_intersection_count=1,
        analyzed_stock_count=1, passed_stock_count=1,
        hot_lists_notes={}, filter_config={}, results=[],
        user_id=uid,
    )


def test_history_is_scoped_to_user(db):
    _save_run(db, "alice")
    _save_run(db, "bob")
    a, ta = db.get_analysis_history(user_id="alice")
    b, tb = db.get_analysis_history(user_id="bob")
    assert ta == 1 and tb == 1, (ta, tb)


def test_history_detail_requires_owner(db):
    _save_run(db, "alice")
    rid = db.get_analysis_history(user_id="alice")[0][0]["id"]
    assert db.get_analysis_run(rid, user_id="alice") is not None
    assert db.get_analysis_run(rid, user_id="bob") is None, "bob 不该读到 alice 的记录"


def test_templates_are_scoped(db):
    db.save_template("t1", {"a": 1}, user_id="alice")
    db.save_template("t2", {"a": 2}, user_id="bob")
    assert len(db.get_templates("alice")) == 1
    assert len(db.get_templates("bob")) == 1


def test_template_same_name_does_not_collide_across_users(db):
    """旧 schema 里 name 是全局 UNIQUE，两个用户同名会冲突。"""
    i1 = db.save_template("同名模板", {"v": 1}, user_id="alice")
    i2 = db.save_template("同名模板", {"v": 2}, user_id="bob")
    assert i1 != i2, "两个用户的同名模板应是不同记录"
    a = db.get_templates("alice")[0]
    b = db.get_templates("bob")[0]
    assert a["config"]["v"] == 1 and b["config"]["v"] == 2, (a, b)


def test_delete_template_only_for_owner(db):
    tid = db.save_template("mine", {}, user_id="alice")
    assert db.delete_template(tid, user_id="bob") is False
    assert db.delete_template(tid, user_id="alice") is True


def test_legacy_data_lands_in_empty_bucket(db):
    """迁移来的旧数据归到 '' —— 新用户看不到，但数据没丢。"""
    # 模拟旧库：先建不带 user_id 的表，再跑 init_db 迁移
    import sqlite3
    path = Path(db._DB_PATH)
    path2 = path.with_name("legacy.db")
    c = sqlite3.connect(path2)
    c.execute("CREATE TABLE analysis_runs (id INTEGER PRIMARY KEY, started_at TEXT, finished_at TEXT)")
    c.execute("INSERT INTO analysis_runs (started_at, finished_at) VALUES ('a','b')")
    c.commit(); c.close()
    # 迁移后应带 user_id 列
    import sqlite3 as _s
    c2 = _s.connect(path2)
    cols = {r[1] for r in c2.execute("PRAGMA table_info(analysis_runs)")}
    c2.close()
    # 直接调用迁移函数验证
    c3 = _s.connect(path2)
    hist._add_user_id_columns(c3)
    rows = c3.execute("SELECT user_id FROM analysis_runs").fetchall()
    assert rows == [("",)], rows
    c3.close()


def test_scheduler_sees_all_users_tasks(db):
    """调度器注册必须看到**所有用户**的任务，否则用户建的任务永不执行。

    这是隔离改造引入的真实回归：`get_scheduled_tasks()` 默认 user_id=''，
    调度器不传参就只读到历史遗留桶，真实用户的任务全部静默不执行
    （实测：建了每分钟任务，2 分钟过去 last_run_at 仍是 None）。
    """
    db.save_scheduled_task("alice任务", "0 * * * *", {"r": 1}, user_id="alice")
    db.save_scheduled_task("bob任务", "0 * * * *", {"r": 1}, user_id="bob")

    # API 视角：只看自己的
    assert len(db.get_scheduled_tasks("alice")) == 1
    assert len(db.get_scheduled_tasks("bob")) == 1
    # 调度器视角：全部
    all_tasks = db.get_scheduled_tasks(None)
    assert {t["name"] for t in all_tasks} == {"alice任务", "bob任务"}, all_tasks

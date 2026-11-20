# -*- coding: utf-8 -*-
"""删除账号后，业务库里的孤儿数据要能被安全清理。

为什么不在删账号时级联：认证库与业务库是分离的，跨库删除没有事务保证。
所以做成一个可重入、可预演的运维操作，而不是隐式的副作用。

默认只清「会继续生效」的表（启用的告警规则会被定时扫描执行、
模拟盘会继续结算）；审计/通知历史/用量默认保留 —— 它们用于追责与计费。

Run: ``python -m pytest update_version/backend/tests/test_orphan_cleanup.py``
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

from core import orphan_cleanup as oc


@pytest.fixture()
def db(tmp_path):
    conn = sqlite3.connect(tmp_path / "biz.db", isolation_level=None)
    conn.execute("CREATE TABLE alert_rule (id INTEGER PRIMARY KEY, user_id TEXT)")
    conn.execute("CREATE TABLE alert_trigger (id INTEGER PRIMARY KEY, rule_id INT, user_id TEXT)")
    conn.execute("CREATE TABLE paper_account (id INTEGER PRIMARY KEY, user_id TEXT)")
    conn.execute("CREATE TABLE paper_trade (id INTEGER PRIMARY KEY, account_id INT, user_id TEXT)")
    conn.execute("CREATE TABLE cron_user_jobs (job_id TEXT PRIMARY KEY, user_id TEXT)")
    conn.execute("CREATE TABLE audit_log (id INTEGER PRIMARY KEY, user_id TEXT)")
    conn.execute("CREATE TABLE llm_usage (id INTEGER PRIMARY KEY, user_id TEXT)")
    # 白名单里出现、但实际没有 user_id 列的表（schema 漂移时的真实情况）
    conn.execute("CREATE TABLE shared_report (id INTEGER PRIMARY KEY)")
    # alive=现存账号；ghost=已删账号
    conn.execute("INSERT INTO alert_rule VALUES (1,'alive'),(2,'ghost')")
    conn.execute("INSERT INTO alert_trigger VALUES (1,1,'alive'),(2,2,'ghost')")
    conn.execute("INSERT INTO paper_account VALUES (1,'alive'),(2,'ghost')")
    conn.execute("INSERT INTO paper_trade VALUES (1,1,'alive'),(2,2,'ghost')")
    conn.execute("INSERT INTO cron_user_jobs VALUES ('j1','alive'),('j2','ghost')")
    conn.execute("INSERT INTO audit_log VALUES (1,'alive'),(2,'ghost')")
    conn.execute("INSERT INTO llm_usage VALUES (1,'alive'),(2,'ghost')")
    yield conn
    conn.close()


def _count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_dry_run_reports_but_deletes_nothing(db):
    r = oc.cleanup_orphans(db, ["alive"], dry_run=True)
    assert r.total_deleted >= 4, r.as_dict()
    assert _count(db, "alert_rule") == 2, "dry_run 不应删数据"
    assert _count(db, "paper_account") == 2


def test_active_tables_are_cleaned(db):
    oc.cleanup_orphans(db, ["alive"])
    # 孤儿被删，现存账号的数据保留
    assert _count(db, "alert_rule") == 1
    assert db.execute("SELECT user_id FROM alert_rule").fetchone()[0] == "alive"
    assert _count(db, "paper_account") == 1
    assert _count(db, "cron_user_jobs") == 1


def test_history_tables_kept_by_default(db):
    r = oc.cleanup_orphans(db, ["alive"])
    assert _count(db, "audit_log") == 2, "审计默认保留（追责用途）"
    assert _count(db, "llm_usage") == 2, "用量默认保留（计费用途）"
    assert "audit_log" not in r.deleted


def test_history_tables_cleaned_when_explicit(db):
    oc.cleanup_orphans(db, ["alive"], include_history=True)
    assert _count(db, "audit_log") == 1
    assert _count(db, "llm_usage") == 1


def test_children_removed_before_parents(db):
    """paper_trade 依赖 paper_account：不能先删父表留下悬空子记录。"""
    r = oc.cleanup_orphans(db, ["alive"])
    assert _count(db, "paper_trade") == 1
    assert _count(db, "paper_account") == 1
    # 剩下的子记录必须还能对上父记录
    orphan_child = db.execute(
        "SELECT COUNT(*) FROM paper_trade t LEFT JOIN paper_account a "
        "ON t.account_id = a.id WHERE a.id IS NULL"
    ).fetchone()[0]
    assert orphan_child == 0, "子表留下了悬空引用"


def test_table_without_user_column_is_skipped(db):
    """白名单里的表若缺 user_id 列（schema 漂移），跳过而不是报错。"""
    r = oc.cleanup_orphans(db, ["alive"])
    assert "shared_report" in r.skipped_tables, r.skipped_tables
    assert "无 user_id 列" in r.skipped_tables["shared_report"]


def test_idempotent(db):
    oc.cleanup_orphans(db, ["alive"])
    r2 = oc.cleanup_orphans(db, ["alive"])
    assert r2.total_deleted == 0, r2.as_dict()


def test_no_known_users_would_delete_everything(db):
    """空账号列表意味着「所有数据都是孤儿」——这是危险默认，必须可见。

    调用方（端点）应拒绝空列表；这里只锁定函数行为，防止有人误以为
    「没有账号 = 不动数据」。
    """
    r = oc.cleanup_orphans(db, [])
    assert r.known_users == 0
    assert r.total_deleted > 0

# -*- coding: utf-8 -*-
"""Round 18：list 函数统一 '' 桶语义 —— `if user_id:` → `if user_id is not None:`。

历史反模式：list 函数用 `if user_id:` 判断是否收窄，`""` 是 falsy 会跳过 WHERE
读全表。'' 是「历史遗留桶」（本地模式 `ADMIN_AUTH_ENABLED=false` 的归属），
语义上必须只读 '' 桶数据，不能读全表。

本文件对**端点可达**的 4 个模块做统一回归：audit / notifier.list_channels /
paper.list_accounts / cron.list_user_jobs（alerts_engine 已由
test_list_scope_empty_string.py 覆盖，hyperopt/llm 语义同构）。

Run: ``python -m pytest update_version/backend/tests/test_list_scope_round18.py``
"""
from __future__ import annotations

import importlib.util
import sys
import time
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _mk_conn(db_path, ddl_and_seed):
    import sqlite3
    conn = sqlite3.connect(db_path)
    conn.executescript(ddl_and_seed)
    conn.commit(); conn.close()
    from contextlib import contextmanager
    @contextmanager
    def _c():
        c = sqlite3.connect(db_path)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()
    return _c


# ---------------------------------------------------------------------------
# audit.list_recent
# ---------------------------------------------------------------------------
def test_audit_list_recent_empty_bucket(tmp_path, monkeypatch):
    audit = _load("v4_audit_r18", BACKEND / "core" / "audit.py")
    db = tmp_path / "a.db"
    _mk_conn(db, """
        CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT,
            action TEXT, resource_type TEXT, resource_id TEXT, status TEXT,
            error_message TEXT, ip TEXT, user_agent TEXT, request_body TEXT, created_at REAL);
        INSERT INTO audit_log (user_id, action, created_at) VALUES
            ('alice','a1',1),('bob','b1',2),('','legacy',3);
    """)
    monkeypatch.setattr(audit, "_conn", _mk_conn(db, ""))
    rows = audit.list_recent("")
    assert {r["action"] for r in rows} == {"legacy"}, rows
    assert len(audit.list_recent(None)) == 3


# ---------------------------------------------------------------------------
# notifier.list_channels
# ---------------------------------------------------------------------------
def test_notifier_list_channels_empty_bucket(tmp_path, monkeypatch):
    nf = _load("v4_notifier_r18", BACKEND / "core" / "notifier.py")
    db = tmp_path / "n.db"
    _mk_conn(db, """
        CREATE TABLE notification_channel (id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT, channel_type TEXT, target TEXT, target_encrypted TEXT,
            enabled INTEGER, quiet_hours_start TEXT, quiet_hours_end TEXT,
            created_at REAL, updated_at REAL);
        INSERT INTO notification_channel (user_id, channel_type, enabled) VALUES
            ('alice','wechat_work',1),('bob','dingtalk',1),('','serverchan',1);
    """)
    monkeypatch.setattr(nf, "_conn", _mk_conn(db, ""))
    # _mask_channel_target 需要 target；给个 stub 避免解密依赖
    monkeypatch.setattr(nf, "_mask_channel_target", lambda ct, raw: raw)
    monkeypatch.setattr(nf, "decrypt_str", lambda s: s)
    rows = nf.list_channels("")
    assert {r["channel_type"] for r in rows} == {"serverchan"}, rows
    assert len(nf.list_channels(None)) == 3


# ---------------------------------------------------------------------------
# paper.list_accounts
# ---------------------------------------------------------------------------
def test_paper_list_accounts_empty_bucket(tmp_path, monkeypatch):
    pt = _load("v4_paper_r18", BACKEND / "modules" / "paper_trading.py")
    db = tmp_path / "p.db"
    _mk_conn(db, """
        CREATE TABLE paper_account (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT,
            name TEXT, initial_capital REAL, cash REAL, is_active INTEGER,
            created_at REAL, updated_at REAL);
        INSERT INTO paper_account (user_id, name, initial_capital, cash, is_active) VALUES
            ('alice','a',1,1,1),('bob','b',1,1,1),('','legacy',1,1,1);
    """)
    monkeypatch.setattr(pt, "_conn", _mk_conn(db, ""))
    rows = pt.list_accounts("")
    assert {r["name"] for r in rows} == {"legacy"}, rows
    assert len(pt.list_accounts(None)) == 3


# ---------------------------------------------------------------------------
# cron.list_user_jobs
# ---------------------------------------------------------------------------
def test_cron_list_user_jobs_empty_bucket(tmp_path, monkeypatch):
    cron = _load("v4_cron_r18", BACKEND / "core" / "cron.py")
    db = tmp_path / "c.db"
    import sqlite3
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE cron_user_jobs (job_id TEXT PRIMARY KEY, user_id TEXT,
        func_name TEXT, cron_expr TEXT, enabled INTEGER, created_at REAL, updated_at REAL)""")
    conn.execute("INSERT INTO cron_user_jobs (job_id, user_id, func_name, created_at) VALUES "
                 "('j1','alice','f',1),('j2','bob','f',2),('j3','','f',3)")
    conn.commit(); conn.close()

    real_conn = sqlite3.connect
    def _get_conn():
        c = real_conn(db)
        c.row_factory = sqlite3.Row
        return c
    monkeypatch.setattr(cron, "get_conn", _get_conn)
    rows = cron.list_user_jobs("")
    assert {r["job_id"] for r in rows} == {"j3"}, rows
    assert len(cron.list_user_jobs(None)) == 3

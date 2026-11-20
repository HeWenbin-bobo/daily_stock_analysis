# -*- coding: utf-8 -*-
"""Round 17：list 端点对**普通登录用户**漏收窄 —— `if user_id:` 把 `""` 当 falsy。

`_read_scope_user_id` 在有会话时返回**本人 id**；但 `list_rules`/`list_triggers`/
`list_logs` 用 `if user_id:` 判断是否收窄，`""`（本地模式 '' 桶、或任何空串）
被当成「不过滤」→ 返回**全表**，普通用户读到所有人的告警规则/触发/通知日志。

修复：`if user_id is not None:` —— None=内部/超管全表；""='' 遗留桶（本地模式）；
其余=该用户。

Run: ``python -m pytest update_version/backend/tests/test_list_scope_empty_string.py``
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def ae(tmp_path, monkeypatch):
    mod = _load("v4_alerts_scope", BACKEND / "modules" / "alerts_engine.py")
    # alerts_engine 用 db.migrate.get_conn；建一个带 user_id 的临时库
    import sqlite3
    db = tmp_path / "a.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE alert_rule (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, "
        "name TEXT, rule_type TEXT, symbol_filter TEXT, params_json TEXT, enabled INTEGER, "
        "cooldown_minutes INTEGER, created_at REAL, updated_at REAL)"
    )
    conn.execute(
        "INSERT INTO alert_rule (user_id, name, rule_type, enabled) VALUES "
        "('alice','a1','t',1),('bob','b1','t',1),('','legacy','t',1)"
    )
    conn.commit(); conn.close()

    from contextlib import contextmanager
    @contextmanager
    def _c():
        c = sqlite3.connect(db)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()
    monkeypatch.setattr(mod, "_conn", _c)
    return mod


def test_list_rules_none_returns_all(ae):
    """None（内部/调度器/超管）→ 全表。"""
    assert len(ae.list_rules(None)) == 3
    assert len(ae.list_rules()) == 3  # 默认无参也应是全表（调度器依赖）


def test_list_rules_scoped_to_user(ae):
    names = {r["name"] for r in ae.list_rules("alice")}
    assert names == {"a1"}, names


def test_list_rules_empty_string_is_legacy_bucket_not_all(ae):
    """'' 必须只读 '' 桶，不能读全表 —— 这是本测试的核心回归。"""
    rows = ae.list_rules("")
    assert {r["name"] for r in rows} == {"legacy"}, rows

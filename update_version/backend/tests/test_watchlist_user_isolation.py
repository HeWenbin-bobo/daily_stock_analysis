# -*- coding: utf-8 -*-
"""自选股必须按用户隔离 —— 否则是最直白的横向越权。

实测（容器内，三个用户各写 8 条）：

    qa_u1 看到 8 条，名称集合里同时有 qa_u2-* 和 qa_u3-* 的条目
    qa_u2、qa_u3 看到**完全相同**的 8 条

根因：``watchlist`` 表根本没有 ``user_id`` 列，
``get_watchlist()`` 是 ``SELECT * FROM watchlist`` —— 无过滤返回全部。

``code`` 还是 UNIQUE 约束，所以不同用户加同一只票会互相覆盖名称/备注。

Run: ``python -m pytest update_version/backend/tests/test_watchlist_user_isolation.py``
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

# history 模块由 endpoints_hot 以文件路径加载，这里同样按路径加载以复用同一实现
_hist_path = BACKEND.parent / "db" / "history.py"
_spec = importlib.util.spec_from_file_location("v4_history_isolation", _hist_path)
hist = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hist)


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(hist, "_DB_PATH", tmp_path / "history.db")
    hist.init_db()
    return hist


def test_each_user_sees_only_their_own(db):
    db.add_to_watchlist("600519", "茅台", "", user_id="alice")
    db.add_to_watchlist("000858", "五粮液", "", user_id="bob")

    alice = db.get_watchlist("alice")
    bob = db.get_watchlist("bob")

    assert [i["code"] for i in alice] == ["600519"], alice
    assert [i["code"] for i in bob] == ["000858"], bob


def test_same_code_can_belong_to_two_users(db):
    """code 不是全局唯一 —— 两个用户都加茅台，各留各的备注。"""
    db.add_to_watchlist("600519", "茅台", "长线", user_id="alice")
    db.add_to_watchlist("600519", "茅台", "短线", user_id="bob")

    alice = db.get_watchlist("alice")
    bob = db.get_watchlist("bob")
    assert len(alice) == 1 and alice[0]["notes"] == "长线", alice
    assert len(bob) == 1 and bob[0]["notes"] == "短线", bob


def test_remove_only_affects_owner(db):
    db.add_to_watchlist("600519", "茅台", "", user_id="alice")
    db.add_to_watchlist("600519", "茅台", "", user_id="bob")

    assert db.remove_from_watchlist("600519", user_id="alice") is True
    assert db.get_watchlist("alice") == []
    assert len(db.get_watchlist("bob")) == 1, "删 alice 的票不该影响 bob"


def test_empty_user_id_does_not_leak_everything(db):
    """user_id 为空时不能返回全部数据（安全默认）。"""
    db.add_to_watchlist("600519", "茅台", "", user_id="alice")
    out = db.get_watchlist("")
    assert out == [] or all(i.get("user_id") in (None, "") for i in out), out

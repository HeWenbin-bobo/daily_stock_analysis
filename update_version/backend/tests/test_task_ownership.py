# -*- coding: utf-8 -*-
"""Round 19：分析任务的 status/cancel/stream 必须按归属收窄。

主项目 ``_tasks`` 注册表不存 user_id（架构限制），task_id 虽随机（48bit）
不可枚举，但可能经日志/SSE 泄漏 —— 知道 task_id 即可读他人分析的完整
``result``（含 LLM 私有分析、passed 股票、error），或取消他人任务。

修复：v2 侧在 run-async 时记 ``task_id → owner``，status/cancel/stream
按会话收窄；未追踪的（本地模式/老任务）放行保持旧行为。

Run: ``python -m pytest update_version/backend/tests/test_task_ownership.py``
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest
from fastapi import HTTPException
from starlette.requests import Request


class _Principal:
    def __init__(self, uid: str, role: str = "user"):
        self.id = uid
        self.username = uid
        self.role = role


def _req(uid: str, role: str = "user"):
    scope = {"type": "http", "method": "GET", "path": "/x",
             "headers": [], "query_string": b""}
    req = Request(scope)
    req.state.current_user = _Principal(uid, role)
    req.state.user_id = uid
    return req


@pytest.fixture()
def eh():
    from api import endpoints_hot
    endpoints_hot._TASK_OWNER.clear()
    yield endpoints_hot
    endpoints_hot._TASK_OWNER.clear()


def test_owner_can_access_own_task(eh):
    eh._TASK_OWNER["task_a"] = ("alice", time.time())
    eh._check_task_owner("task_a", _req("alice"))  # 不抛即通过


def test_other_user_gets_404_not_403(eh):
    """他人访问 → 404（不泄露任务存在性），不是 403。"""
    eh._TASK_OWNER["task_a"] = ("alice", time.time())
    with pytest.raises(HTTPException) as ei:
        eh._check_task_owner("task_a", _req("bob"))
    assert ei.value.status_code == 404


def test_untracked_task_allowed(eh):
    """未追踪的任务（本地模式/映射被清）→ 放行，保持旧行为。"""
    eh._check_task_owner("task_untracked", _req("bob"))


def test_sweep_removes_expired(eh):
    eh._TASK_OWNER["task_old"] = ("alice", time.time() - eh._TASK_OWNER_TTL - 10)
    eh._TASK_OWNER["task_new"] = ("alice", time.time())
    eh._sweep_task_owner()
    assert "task_old" not in eh._TASK_OWNER
    assert "task_new" in eh._TASK_OWNER


def test_sweep_caps_max_entries(eh):
    for i in range(eh._TASK_OWNER_MAX + 5):
        eh._TASK_OWNER[f"task_{i}"] = ("alice", time.time() + i)
    eh._sweep_task_owner()
    assert len(eh._TASK_OWNER) <= eh._TASK_OWNER_MAX
    # 最旧的被淘汰，最新的保留
    assert f"task_{eh._TASK_OWNER_MAX + 4}" in eh._TASK_OWNER

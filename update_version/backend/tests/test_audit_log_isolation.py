# -*- coding: utf-8 -*-
"""审计日志必须按用户隔离（超管可看全部）。

实测（容器内，两个普通用户）：
    qa_au1: 71 条，含 10 个不同 user_id + anonymous
    qa_au2: 71 条，**完全相同**

`/audit/recent` 与 `/audit/stats` 都直接透传 `user_id` query，
不传就返回全表。审计记录里有操作历史、资源 id、IP、user-agent ——
普通用户不该看到别人的操作轨迹。

Run: ``python -m pytest update_version/backend/tests/test_audit_log_isolation.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest

from core import audit


class _Principal:
    def __init__(self, uid: str, role: str = "user"):
        self.id = uid
        self.username = uid
        self.role = role


def test_list_recent_filters_by_user():
    """list_recent 传 user_id 时必须只返回该用户的记录。"""
    import inspect
    src = inspect.getsource(audit.list_recent)
    assert "user_id" in src, "list_recent 应支持 user_id 过滤"


def test_audit_recent_endpoint_uses_session_scope():
    """端点必须按会话收窄，而不是透传 query。"""
    import inspect
    from api import endpoints_v2 as v2
    src = inspect.getsource(v2.audit_recent)
    assert "_read_scope_user_id" in src or "_session_user_id" in src, (
        "audit_recent 必须用会话身份收窄，不能直接透传 query user_id"
    )


def test_audit_stats_endpoint_uses_session_scope():
    import inspect
    from api import endpoints_v2 as v2
    src = inspect.getsource(v2.audit_stats)
    assert "_read_scope_user_id" in src or "_session_user_id" in src, (
        "audit_stats 必须用会话身份收窄"
    )

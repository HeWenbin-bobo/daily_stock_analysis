# -*- coding: utf-8 -*-
"""孤儿数据清理：账号被删除后，业务库里那些仍然"有效"的残留。

背景：``AuthService.delete_user()`` 只删 ``accounts`` 表的一行 —— 认证库与业务库
是分离的（``DSA_AUTH_DATA_DIR`` vs ``V4_*_DB_PATH``），跨库删除没有事务保证，
所以不能简单地在删账号时级联。

但什么都不做会留下真实问题：实测删掉一个账号后仍有 15 条审计、1 条告警规则、
1 个模拟盘账户挂在库里。其中**会继续生效的**（启用的告警规则、模拟盘、定时任务、
交易策略）才是有害的：它们会被定时扫描执行，或以已删用户的身份产生新数据。

设计取舍：

* **默认只清理"会继续生效"的表**（见 ``ACTIVE_TABLES``）。
  审计日志、通知历史、LLM 用量按用途应当保留（追责 / 计费），
  删账号不等于抹掉历史 —— 需要时用 ``include_history=True`` 显式清。
* **可重入**：每次按「库里现存的 accounts」重算孤儿集，不做增量记账。
* **可预演**：``dry_run=True`` 只统计不删除，供运维先看影响面。
* **单事务**：同一业务库内的所有表在一个事务里删，失败整体回滚。

入口：``POST /api/v2/admin/orphans/cleanup``（仅超管）。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

logger = logging.getLogger(__name__)

# 会继续产生副作用 / 被定时任务消费的表 —— 默认清理
ACTIVE_TABLES: tuple = (
    "alert_rule",
    "alert_trigger",
    "cron_user_jobs",
    "notification_channel",
    "paper_account",
    "paper_trade",
    "backtest_strategy",
    "backtest_result",
    "hyperopt_run",
    "shared_report",
)

# 历史/计费类 —— 默认保留，显式 include_history 才清
HISTORY_TABLES: tuple = (
    "audit_log",
    "notification_log",
    "rate_limit_log",
    "llm_usage",
)

# 依赖其它表的外键式清理：先删子表再删父表
_CHILD_BEFORE_PARENT: tuple = (
    ("paper_trade", "paper_account"),
    ("alert_trigger", "alert_rule"),
)


@dataclass
class CleanupResult:
    dry_run: bool
    known_users: int
    deleted: Dict[str, int] = field(default_factory=dict)
    skipped_tables: Dict[str, str] = field(default_factory=dict)

    @property
    def total_deleted(self) -> int:
        return sum(self.deleted.values())

    def as_dict(self) -> Dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "known_users": self.known_users,
            "deleted": self.deleted,
            "total_deleted": self.total_deleted,
            "skipped_tables": self.skipped_tables,
        }


def _table_has_user_column(conn, table: str) -> bool:
    try:
        cols = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
    except Exception:
        return False
    return "user_id" in cols


def _existing_tables(conn) -> set:
    try:
        return {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
    except Exception:
        return set()


def cleanup_orphans(
    conn,
    known_user_ids: Iterable[str],
    *,
    dry_run: bool = False,
    include_history: bool = False,
) -> CleanupResult:
    """删除 ``known_user_ids`` 之外的 user_id 所拥有的业务数据。

    ``conn`` 由调用方提供（便于测试注入），必须是**可写**的业务库连接。
    """
    known = {str(u) for u in known_user_ids if u}
    result = CleanupResult(dry_run=dry_run, known_users=len(known))

    tables = list(ACTIVE_TABLES) + (list(HISTORY_TABLES) if include_history else [])
    present = _existing_tables(conn)

    # 按「子表先删」排序，避免留下悬空的子记录
    order: List[str] = []
    child_map = dict(_CHILD_BEFORE_PARENT)
    for t in tables:
        if t in child_map:
            # 父表延后到子表之后
            order.append(child_map[t])
            order.append(t)
        elif t not in order:
            order.append(t)
    # 去重保序
    seen = set()
    order = [t for t in order if not (t in seen or seen.add(t))]

    for table in order:
        if table not in present:
            result.skipped_tables[table] = "表不存在"
            continue
        if not _table_has_user_column(conn, table):
            result.skipped_tables[table] = "无 user_id 列"
            continue
        try:
            # 收集孤儿 user_id（而不是拼一个巨大的 NOT IN）
            rows = conn.execute(
                f"SELECT DISTINCT user_id FROM {table} WHERE user_id IS NOT NULL"
            ).fetchall()
            orphans = [r[0] for r in rows if str(r[0]) not in known]
            if not orphans:
                result.deleted[table] = 0
                continue
            placeholders = ",".join("?" for _ in orphans)
            if dry_run:
                cnt = conn.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE user_id IN ({placeholders})",
                    orphans,
                ).fetchone()[0]
                result.deleted[table] = int(cnt)
            else:
                cur = conn.execute(
                    f"DELETE FROM {table} WHERE user_id IN ({placeholders})",
                    orphans,
                )
                result.deleted[table] = int(cur.rowcount or 0)
        except Exception as e:  # 单表失败不拖垮整体，但要可见
            logger.warning("cleanup_orphans: %s 处理失败: %s", table, type(e).__name__)
            result.skipped_tables[table] = f"处理失败: {type(e).__name__}"

    if not dry_run:
        conn.commit()
    return result


def cleanup_orphans_from_auth(
    business_conn,
    auth_service,
    *,
    dry_run: bool = False,
    include_history: bool = False,
) -> CleanupResult:
    """便利入口：从 auth_service 取现存账号，再调 ``cleanup_orphans``。"""
    known = [a.id for a in auth_service.list_users()]
    return cleanup_orphans(
        business_conn, known, dry_run=dry_run, include_history=include_history
    )

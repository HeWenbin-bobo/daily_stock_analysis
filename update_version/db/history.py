# -*- coding: utf-8 -*-
"""
分析历史记录持久化 —— SQLite 存储
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional, Tuple

logger = logging.getLogger(__name__)

# 数据库路径：update_version/data/history.db
# ★ 探索期修复(数据损坏事故)：支持 V4_HISTORY_PATH 覆盖。
#   默认路径位于容器的 bind mount 目录，宿主机跑测试时若不重定向，
#   会与运行中的容器并发写同一 SQLite 文件而写坏库。
_DB_DIR = Path(__file__).resolve().parent.parent / "data"
_DB_PATH = Path(os.environ.get("V4_HISTORY_PATH") or (_DB_DIR / "history.db"))


def _ensure_db_dir() -> None:
    """确保数据库目录存在。

    ★ 探索期修复：V4_HISTORY_PATH 可指向任意位置，此时要创建的是
      `_DB_PATH.parent` 而不是默认的 `_DB_DIR`。旧写法在覆盖路径指向
      尚不存在的子目录时，`sqlite3.connect` 抛 `unable to open database file`。
    """
    _DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if _DB_DIR != _DB_PATH.parent:
        _DB_DIR.mkdir(parents=True, exist_ok=True)


@contextmanager
def _get_conn() -> Generator[sqlite3.Connection, None, None]:
    """获取数据库连接（自动提交/关闭）。

    ★ 探索期修复(并发锁)：`sqlite3.connect()` 的默认 timeout 是 **5 秒**，
      而 `db/migrate.get_conn()`（v2_dev.db）用的是 30 秒。history.db 有多个
      写入方：cron 的异动扫描（每 5 分钟）、用户定时任务、大盘复盘落库、
      以及 API 的保存/删除请求。持有写锁的一方稍慢（akshare 抓取、LLM 调用
      期间仍在事务里），其它写入方 5 秒后就抛 `database is locked`。
      与主库统一到 30 秒，并在 busy 时让 SQLite 自己等而不是立刻失败。
    """
    _ensure_db_dir()
    conn = sqlite3.connect(str(_DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


_TABLES_NEEDING_USER_ID = ("analysis_runs", "analysis_templates", "scheduled_tasks")


def _migrate_templates_composite_unique(conn) -> None:
    """把 ``analysis_templates.name`` 的全局 UNIQUE 改成 ``(user_id, name)``。

    旧 schema 是 ``name TEXT NOT NULL UNIQUE`` —— 两个用户不能建同名模板，
    后建的那个会因冲突失败。这既是可用性问题，也暴露了"模板不分用户"的设计。
    """
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='analysis_templates'"
        ).fetchone()
        if not exists:
            return
        cols = {row[1] for row in conn.execute("PRAGMA table_info(analysis_templates)")}
        if "user_id" not in cols:
            return  # 交给 _add_user_id_columns 先补列
        # 判断是否已经是 (user_id, name) 复合唯一：查索引里的列组合
        already_composite = False
        for idx_row in conn.execute("PRAGMA index_list(analysis_templates)").fetchall():
            name, unique = idx_row[1], idx_row[2]
            if not unique:
                continue
            cols = [r[2] for r in conn.execute(f"PRAGMA index_info({name})").fetchall()]
            if cols == ["user_id", "name"]:
                already_composite = True
                break
        if already_composite:
            return
        # 没有复合唯一、但表里还有 UNIQUE 约束 → 是旧 schema，需要重建
        has_any_unique = any(r[2] for r in conn.execute("PRAGMA index_list(analysis_templates)").fetchall())
        if not has_any_unique:
            return
        logger.info("rebuilding analysis_templates with (user_id, name) unique")
        conn.executescript("""
            ALTER TABLE analysis_templates RENAME TO analysis_templates_legacy;
            CREATE TABLE analysis_templates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                config TEXT NOT NULL DEFAULT '{}',
                is_default INTEGER DEFAULT 0,
                created_at TEXT DEFAULT (datetime('now', 'localtime')),
                updated_at TEXT DEFAULT (datetime('now', 'localtime')),
                UNIQUE(user_id, name)
            );
            INSERT INTO analysis_templates (id, user_id, name, description, config, is_default, created_at, updated_at)
                SELECT id, COALESCE(user_id, ''), name, description, config, is_default, created_at, updated_at
                FROM analysis_templates_legacy;
            DROP TABLE analysis_templates_legacy;
        """)
    except Exception as e:
        logger.warning("templates 复合唯一迁移失败: %s", type(e).__name__)


def _add_user_id_columns(conn) -> None:
    """给用户私有的历史表补 ``user_id`` 列（幂等）。

    旧库这些表完全没有归属字段：任何登录用户都能看到全部分析历史与模板。
    ``ALTER TABLE ADD COLUMN`` 带默认值 '' 即可，不需要重建表 ——
    它们没有依赖 user_id 的唯一约束。

    旧数据统一归到 ``''``（历史遗留桶），与旧版"所有人共用"的语义一致。
    """
    for table in _TABLES_NEEDING_USER_ID:
        try:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            if not exists:
                continue
            cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            if "user_id" not in cols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN user_id TEXT NOT NULL DEFAULT ''")
                logger.info("added user_id column to %s", table)
        except Exception as e:
            logger.warning("给 %s 补 user_id 失败: %s", table, type(e).__name__)


def _migrate_watchlist_user_isolation(conn) -> None:
    """把旧版 ``watchlist``（无 user_id、code 全局唯一）迁到按用户隔离的 schema。

    旧数据没有归属信息，统一归到 ``user_id=''``（历史遗留桶）——
    那正是旧版本"所有人共用一份"的语义，迁移后至少不再互相覆盖。
    这样已有部署升级时不会丢数据，也不会把旧数据错算给某个真实用户。
    """
    cols = {row[1] for row in conn.execute("PRAGMA table_info(watchlist)")}
    if not cols or "user_id" in cols:
        return
    logger.info("migrating watchlist to per-user isolation (old schema has no user_id)")
    conn.executescript("""
        ALTER TABLE watchlist RENAME TO watchlist_legacy;
        CREATE TABLE watchlist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL DEFAULT '',
            code TEXT NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            notes TEXT DEFAULT '',
            created_at TEXT DEFAULT (datetime('now', 'localtime')),
            UNIQUE(user_id, code)
        );
        INSERT INTO watchlist (user_id, code, name, notes, created_at)
            SELECT '', code, name, notes, created_at FROM watchlist_legacy;
        DROP TABLE watchlist_legacy;
    """)


def init_db() -> None:
    """初始化数据库表结构（幂等）。"""
    with _get_conn() as conn:
        # 先迁旧表（必须在 CREATE TABLE IF NOT EXISTS 之前：旧库已存在同名表，
        # 直接建表会被 IF NOT EXISTS 跳过，user_id 列永远补不上）
        try:
            has_watchlist = bool(conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='watchlist'"
            ).fetchone())
            if has_watchlist:
                _migrate_watchlist_user_isolation(conn)
            _add_user_id_columns(conn)
            _migrate_templates_composite_unique(conn)
        except Exception as e:
            logger.warning("watchlist 迁移失败（继续用旧结构）: %s", type(e).__name__)
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS analysis_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL DEFAULT '',
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL,
                duration_seconds REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'ok',
                hot_lists_summary TEXT DEFAULT '{}',
                hot_lists_status TEXT DEFAULT '{}',
                hot_lists_notes TEXT DEFAULT '{}',
                raw_intersection_count INTEGER DEFAULT 0,
                filtered_intersection_count INTEGER DEFAULT 0,
                analyzed_stock_count INTEGER DEFAULT 0,
                passed_stock_count INTEGER DEFAULT 0,
                filter_config TEXT DEFAULT '{}',
                filtered_stocks TEXT DEFAULT '[]',
                created_at TEXT DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS analysis_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL,
                code TEXT NOT NULL,
                name TEXT NOT NULL,
                in_sources TEXT DEFAULT '[]',
                analyses TEXT DEFAULT '[]',
                pass_reason TEXT DEFAULT '',
                avg_score REAL DEFAULT 0.0,
                final_advice TEXT DEFAULT '',
                FOREIGN KEY (run_id) REFERENCES analysis_runs(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_results_run_id ON analysis_results(run_id);
            CREATE INDEX IF NOT EXISTS idx_runs_created_at ON analysis_runs(created_at DESC);

            -- 自选股跟踪
            CREATE TABLE IF NOT EXISTS watchlist (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL DEFAULT '',
                code TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                notes TEXT DEFAULT '',
                created_at TEXT DEFAULT (datetime('now', 'localtime')),
                -- ★ 自选股必须按用户隔离：code 只在同一用户内唯一。
                --   旧 schema 是 `code TEXT NOT NULL UNIQUE`，看似"防重复"，
                --   实际让不同用户加同一只票互相覆盖，且列表接口无过滤返回全部。
                UNIQUE(user_id, code)
            );

            -- 分析模板（过滤规则预设）
            CREATE TABLE IF NOT EXISTS analysis_templates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                config TEXT NOT NULL DEFAULT '{}',
                is_default INTEGER DEFAULT 0,
                created_at TEXT DEFAULT (datetime('now', 'localtime')),
                updated_at TEXT DEFAULT (datetime('now', 'localtime')),
                -- 同一用户内模板名唯一；不同用户可以重名（旧 schema 是全局 UNIQUE）
                UNIQUE(user_id, name)
            );

            -- 定时任务
            CREATE TABLE IF NOT EXISTS scheduled_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL,
                enabled INTEGER DEFAULT 1,
                cron_expr TEXT NOT NULL,
                config TEXT NOT NULL DEFAULT '{}',
                last_run_at TEXT,
                last_status TEXT,
                last_result_id INTEGER,
                created_at TEXT DEFAULT (datetime('now', 'localtime')),
                updated_at TEXT DEFAULT (datetime('now', 'localtime'))
            );

            -- 大盘复盘（每日报告）
            CREATE TABLE IF NOT EXISTS market_reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                review_date TEXT NOT NULL UNIQUE,
                region TEXT NOT NULL DEFAULT 'cn',
                status TEXT NOT NULL DEFAULT 'ok',
                summary TEXT DEFAULT '',
                breadth_json TEXT DEFAULT '{}',
                indices_json TEXT DEFAULT '{}',
                sectors_json TEXT DEFAULT '{}',
                signals_json TEXT DEFAULT '{}',
                report_markdown TEXT DEFAULT '',
                duration_seconds REAL DEFAULT 0.0,
                error TEXT DEFAULT '',
                created_at TEXT DEFAULT (datetime('now', 'localtime'))
            );

            CREATE INDEX IF NOT EXISTS idx_watchlist_code ON watchlist(code);
            CREATE INDEX IF NOT EXISTS idx_templates_name ON analysis_templates(name);
            CREATE INDEX IF NOT EXISTS idx_market_reviews_date ON market_reviews(review_date DESC);
        """)
        # ★ 迭代1：为已存在的 analysis_runs 表补 filtered_stocks 列（CREATE IF NOT EXISTS 不改旧表）
        try:
            conn.execute("ALTER TABLE analysis_runs ADD COLUMN filtered_stocks TEXT DEFAULT '[]'")
        except Exception:
            pass  # 列已存在
    logger.info("数据库已初始化: %s", _DB_PATH)


def save_analysis_run(
    *,
    started_at: str,
    finished_at: str,
    duration_seconds: float,
    status: str,
    hot_lists_summary: Dict[str, int],
    hot_lists_status: Dict[str, str],
    hot_lists_notes: Dict[str, str],
    raw_intersection_count: int,
    filtered_intersection_count: int,
    analyzed_stock_count: int,
    passed_stock_count: int,
    filter_config: Dict[str, Any],
    results: List[Dict[str, Any]],
    filtered_stocks: Optional[List[Dict[str, Any]]] = None,
    user_id: str = "",
) -> int:
    """
    保存一次完整的分析记录到数据库（``user_id`` 为归属用户）。

    Returns:
        新记录的 ID
    """
    with _get_conn() as conn:
        cursor = conn.execute(
            """
            INSERT INTO analysis_runs (
                user_id, started_at, finished_at, duration_seconds, status,
                hot_lists_summary, hot_lists_status, hot_lists_notes,
                raw_intersection_count, filtered_intersection_count,
                analyzed_stock_count, passed_stock_count, filter_config,
                filtered_stocks
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id or "",
                started_at,
                finished_at,
                duration_seconds,
                status,
                json.dumps(hot_lists_summary, ensure_ascii=False),
                json.dumps(hot_lists_status, ensure_ascii=False),
                json.dumps(hot_lists_notes, ensure_ascii=False),
                raw_intersection_count,
                filtered_intersection_count,
                analyzed_stock_count,
                passed_stock_count,
                json.dumps(filter_config, ensure_ascii=False),
                json.dumps(filtered_stocks or [], ensure_ascii=False),
            ),
        )
        run_id = cursor.lastrowid

        # 批量插入结果
        if results:
            conn.executemany(
                """
                INSERT INTO analysis_results (
                    run_id, code, name, in_sources, analyses,
                    pass_reason, avg_score, final_advice
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        run_id,
                        r.get("code", ""),
                        r.get("name", ""),
                        json.dumps(r.get("in_sources", []), ensure_ascii=False),
                        json.dumps(r.get("analyses", []), ensure_ascii=False),
                        r.get("pass_reason", ""),
                        r.get("avg_score", 0.0),
                        r.get("final_advice", ""),
                    )
                    for r in results
                ],
            )

    logger.info("分析记录已保存: run_id=%d, 结果 %d 条", run_id, len(results))
    return run_id


def _row_to_run_dict(row: sqlite3.Row, results: List[Dict[str, Any]]) -> Dict[str, Any]:
    """将 analysis_runs 行 + 该次 results 拼装为标准字典。"""
    try:
        filtered_stocks = json.loads(row["filtered_stocks"] or "[]")
    except (KeyError, TypeError, json.JSONDecodeError):
        filtered_stocks = []
    return {
        "id": row["id"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "duration_seconds": row["duration_seconds"],
        "status": row["status"],
        "hot_lists_summary": json.loads(row["hot_lists_summary"] or "{}"),
        "hot_lists_status": json.loads(row["hot_lists_status"] or "{}"),
        "hot_lists_notes": json.loads(row["hot_lists_notes"] or "{}"),
        "raw_intersection_count": row["raw_intersection_count"],
        "filtered_intersection_count": row["filtered_intersection_count"],
        "analyzed_stock_count": row["analyzed_stock_count"],
        "passed_stock_count": row["passed_stock_count"],
        "filter_config": json.loads(row["filter_config"] or "{}"),
        "results": results,
        # ★ 迭代1：持久化"未通过过滤"股票，历史/对比/PDF 也能展示
        "filtered_stocks": filtered_stocks,
    }


def _build_results(result_rows: List[sqlite3.Row]) -> List[Dict[str, Any]]:
    """从 analysis_results 行构造结果列表。"""
    return [
        {
            "code": rr["code"],
            "name": rr["name"],
            "in_sources": json.loads(rr["in_sources"] or "[]"),
            "analyses": json.loads(rr["analyses"] or "[]"),
            "pass_reason": rr["pass_reason"],
            "avg_score": rr["avg_score"],
            "final_advice": rr["final_advice"],
        }
        for rr in result_rows
    ]


def get_analysis_history(
    *,
    page: int = 1,
    page_size: int = 20,
    user_id: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], int]:
    """
    查询分析历史记录（分页）。

    ``user_id`` 为 None 时返回全部（仅内部/运维使用）；给定时只返回该用户的。
    旧数据 user_id 为 ''（历史遗留桶），因此**不要**用 None 作为"匿名用户"的默认，
    否则匿名调用会看到所有人的历史。

    Returns:
        (items, total)

    Performance: 单页 results 用一次 `IN (...)` 批查取代之前对每行单查，
    消除 N+1 问题。

    排序：created_at DESC，加 id DESC 作为决胜排序（同秒插入多行时避免不确定）。
    """
    with _get_conn() as conn:
        if user_id is None:
            total = conn.execute("SELECT COUNT(*) FROM analysis_runs").fetchone()[0]
            where = ""
            params: tuple = ()
        else:
            uid = user_id or ""
            total = conn.execute(
                "SELECT COUNT(*) FROM analysis_runs WHERE user_id = ?", (uid,)
            ).fetchone()[0]
            where = "WHERE user_id = ?"
            params = (uid,)
        offset = (page - 1) * page_size
        rows = conn.execute(
            f"""
            SELECT * FROM analysis_runs
            {where}
            ORDER BY created_at DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            (*params, page_size, offset),
        ).fetchall()

        if not rows:
            return [], total

        # 单次 IN(...) 批查该页所有 run 的 results
        run_ids = [r["id"] for r in rows]
        placeholders = ",".join("?" for _ in run_ids)
        result_rows = conn.execute(
            f"""
            SELECT * FROM analysis_results
            WHERE run_id IN ({placeholders})
            ORDER BY avg_score DESC
            """,
            run_ids,
        ).fetchall()

        # 按 run_id 分组
        grouped: Dict[int, List[sqlite3.Row]] = {rid: [] for rid in run_ids}
        for rr in result_rows:
            grouped.setdefault(rr["run_id"], []).append(rr)

        items = [_row_to_run_dict(r, _build_results(grouped[r["id"]])) for r in rows]

    return items, total


def get_analysis_run(run_id: int, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """查询单次分析记录（含结果）。传 user_id 时仅返回该用户的（防按 id 直读）。"""
    with _get_conn() as conn:
        if user_id is None:
            row = conn.execute(
                "SELECT * FROM analysis_runs WHERE id = ?", (run_id,)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM analysis_runs WHERE id = ? AND user_id = ?",
                (run_id, user_id or ""),
            ).fetchone()
        if not row:
            return None

        result_rows = conn.execute(
            "SELECT * FROM analysis_results WHERE run_id = ? ORDER BY avg_score DESC",
            (run_id,),
        ).fetchall()

        return _row_to_run_dict(row, _build_results(result_rows))


def delete_analysis_run(run_id: int, user_id: Optional[str] = None) -> bool:
    """删除一次分析记录（级联删除结果）。

    ``user_id=None``（默认，内部/本地模式）不收窄；传入时仅允许删除该用户的记录，
    防止按 id 横向删除他人历史。
    """
    with _get_conn() as conn:
        if user_id is None:
            cursor = conn.execute("DELETE FROM analysis_runs WHERE id = ?", (run_id,))
        else:
            cursor = conn.execute(
                "DELETE FROM analysis_runs WHERE id = ? AND user_id = ?",
                (run_id, user_id or ""),
            )
        return cursor.rowcount > 0


# ============================================================
# 自选股 CRUD
# ============================================================
def get_watchlist(user_id: str = "") -> List[Dict[str, Any]]:
    """取某个用户的自选股。

    ``user_id`` 缺省为 ``''``（历史遗留桶），**不会**返回其它用户的数据 ——
    旧实现是 ``SELECT * FROM watchlist``，任何登录用户都能看到全部人的自选。
    """
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM watchlist WHERE user_id = ? ORDER BY created_at DESC",
            (user_id or "",),
        ).fetchall()
        return [dict(r) for r in rows]

def add_to_watchlist(code: str, name: str = "", notes: str = "", user_id: str = "") -> int:
    """新增/更新某用户的自选股（同一用户内 code 唯一）。"""
    uid = user_id or ""
    # ★ 修复：保留原 id 与 created_at，只更新 name/notes；返回原 id
    with _get_conn() as conn:
        cursor = conn.execute(
            """
            INSERT INTO watchlist (user_id, code, name, notes) VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id, code) DO UPDATE SET name=excluded.name, notes=excluded.notes
            """,
            (uid, code, name, notes),
        )
        # ON CONFLICT DO UPDATE 不更新时 lastrowid 可能为 0，回查真实 id
        if cursor.lastrowid:
            return cursor.lastrowid
        row = conn.execute(
            "SELECT id FROM watchlist WHERE user_id = ? AND code = ?", (uid, code)
        ).fetchone()
        return int(row["id"]) if row else 0

def remove_from_watchlist(code: str, user_id: str = "") -> bool:
    """只删当前用户自己的自选（缺省为历史遗留桶）。"""
    with _get_conn() as conn:
        cursor = conn.execute(
            "DELETE FROM watchlist WHERE user_id = ? AND code = ?",
            (user_id or "", code),
        )
        return cursor.rowcount > 0

def is_in_watchlist(code: str, user_id: str = "") -> bool:
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM watchlist WHERE user_id = ? AND code = ?",
            (user_id or "", code),
        ).fetchone()
        return row is not None


# ============================================================
# 分析模板 CRUD
# ============================================================
def get_templates(user_id: str = "") -> List[Dict[str, Any]]:
    """当前用户的分析模板（旧数据归到 '' 历史遗留桶）。"""
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM analysis_templates WHERE user_id = ? ORDER BY is_default DESC, name",
            (user_id or "",),
        ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["config"] = json.loads(d.get("config") or "{}")
            result.append(d)
        return result

def get_template(template_id: int, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """按 id 取模板；传 user_id 时仅返回该用户的（防按 id 直读他人模板）。"""
    with _get_conn() as conn:
        if user_id is None:
            row = conn.execute(
                "SELECT * FROM analysis_templates WHERE id = ?", (template_id,)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM analysis_templates WHERE id = ? AND user_id = ?",
                (template_id, user_id or ""),
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["config"] = json.loads(d.get("config") or "{}")
        return d

def save_template(name: str, config: Dict[str, Any], description: str = "",
                  is_default: bool = False, user_id: str = "") -> int:
    """保存模板（同一用户内同名覆盖）。

    注意 ``name`` 在旧 schema 里是全局 UNIQUE —— 两个用户不能重名。
    这里改为「先查本用户是否已有同名，有则更新、无则插入」，避开跨用户重名冲突。
    """
    uid = user_id or ""
    with _get_conn() as conn:
        if is_default:
            conn.execute("UPDATE analysis_templates SET is_default = 0 WHERE user_id = ?", (uid,))
        existing = conn.execute(
            "SELECT id FROM analysis_templates WHERE user_id = ? AND name = ?", (uid, name)
        ).fetchone()
        if existing:
            conn.execute(
                """UPDATE analysis_templates SET description=?, config=?, is_default=?,
                   updated_at=datetime('now', 'localtime') WHERE id=?""",
                (description, json.dumps(config, ensure_ascii=False),
                 1 if is_default else 0, existing["id"]),
            )
            return int(existing["id"])
        cursor = conn.execute(
            """INSERT INTO analysis_templates (user_id, name, description, config, is_default, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, datetime('now', 'localtime'), datetime('now', 'localtime'))""",
            (uid, name, description, json.dumps(config, ensure_ascii=False),
             1 if is_default else 0),
        )
        return cursor.lastrowid

def delete_template(template_id: int, user_id: Optional[str] = None) -> bool:
    """删除模板；传 user_id 时只能删自己的。"""
    with _get_conn() as conn:
        if user_id is None:
            cursor = conn.execute("DELETE FROM analysis_templates WHERE id = ?", (template_id,))
        else:
            cursor = conn.execute(
                "DELETE FROM analysis_templates WHERE id = ? AND user_id = ?",
                (template_id, user_id or ""),
            )
        return cursor.rowcount > 0


# ============================================================
# 定时任务 CRUD
# ============================================================
def get_scheduled_tasks(user_id: Optional[str] = "") -> List[Dict[str, Any]]:
    """定时任务。

    ``user_id=None`` 返回**全部用户**的（仅供调度器注册用）；
    传字符串则只返回该用户的（API 一律走这条）。
    """
    with _get_conn() as conn:
        if user_id is None:
            rows = conn.execute(
                "SELECT * FROM scheduled_tasks ORDER BY created_at DESC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM scheduled_tasks WHERE user_id = ? ORDER BY created_at DESC",
                (user_id or "",),
            ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["config"] = json.loads(d.get("config") or "{}")
            result.append(d)
        return result

def get_scheduled_task(task_id: int, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """查询单个定时任务。``user_id=None``（默认，内部/调度器）不收窄；
    传入时仅返回该用户的任务（防按 id 直读/触发他人任务）。"""
    with _get_conn() as conn:
        if user_id is None:
            row = conn.execute("SELECT * FROM scheduled_tasks WHERE id = ?", (task_id,)).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM scheduled_tasks WHERE id = ? AND user_id = ?",
                (task_id, user_id or ""),
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["config"] = json.loads(d.get("config") or "{}")
        return d

def save_scheduled_task(name: str, cron_expr: str, config: Dict[str, Any], enabled: bool = True,
                        task_id: Optional[int] = None, user_id: str = "") -> int:
    with _get_conn() as conn:
        if task_id:
            # 更新时带 user_id 条件：不允许改他人的任务
            cur = conn.execute(
                "UPDATE scheduled_tasks SET name=?, cron_expr=?, config=?, enabled=?, "
                "updated_at=datetime('now','localtime') WHERE id=? AND user_id=?",
                (name, cron_expr, json.dumps(config, ensure_ascii=False), 1 if enabled else 0,
                 task_id, user_id or ""),
            )
            # ★ Round 21 修复(L10)：UPDATE 0 行说明 task_id 不存在，不再静默"假成功"
            if cur.rowcount == 0:
                raise ValueError(f"定时任务 {task_id} 不存在，无法更新")
            return task_id
        else:
            cursor = conn.execute(
                "INSERT INTO scheduled_tasks (user_id, name, cron_expr, config, enabled) VALUES (?, ?, ?, ?, ?)",
                (user_id or "", name, cron_expr, json.dumps(config, ensure_ascii=False),
                 1 if enabled else 0),
            )
            return cursor.lastrowid

def update_task_run(task_id: int, status: str, result_id: Optional[int] = None) -> None:
    with _get_conn() as conn:
        if result_id is not None:
            conn.execute(
                "UPDATE scheduled_tasks SET last_run_at=datetime('now','localtime'), last_status=?, last_result_id=?, updated_at=datetime('now','localtime') WHERE id=?",
                (status, result_id, task_id),
            )
        else:
            conn.execute(
                "UPDATE scheduled_tasks SET last_run_at=datetime('now','localtime'), last_status=?, updated_at=datetime('now','localtime') WHERE id=?",
                (status, task_id),
            )

def reset_stuck_running_tasks() -> int:
    """把 last_status='running' 的定时任务重置为 'stale'。

    ★ 修复(重启悬挂)：手动触发定时任务后，落库 watcher 是 _spawn_scheduled_watcher
      启动的守护线程，随旧进程消失；后端重启后该任务 last_status 永远卡在 'running'
      （无任何恢复机制，UI 显示"运行中"但实际早已中断）。
      应用启动时调用本函数，把所有遗留 running 标记为 stale（中断/未完成），
      让用户看到真实状态并可重新执行。
    """
    with _get_conn() as conn:
        cur = conn.execute(
            "UPDATE scheduled_tasks SET last_status='stale', updated_at=datetime('now','localtime') WHERE last_status='running'"
        )
        return cur.rowcount

def delete_scheduled_task(task_id: int, user_id: Optional[str] = None) -> bool:
    """删除定时任务。``user_id=None``（默认，内部）不收窄；传入时仅允许删该用户的。"""
    with _get_conn() as conn:
        if user_id is None:
            cursor = conn.execute("DELETE FROM scheduled_tasks WHERE id = ?", (task_id,))
        else:
            cursor = conn.execute(
                "DELETE FROM scheduled_tasks WHERE id = ? AND user_id = ?",
                (task_id, user_id or ""),
            )
        return cursor.rowcount > 0


# ============================================================
# 大盘复盘 CRUD
# ============================================================
def save_market_review(
    *,
    review_date: str,
    region: str = "cn",
    status: str = "ok",
    summary: str = "",
    breadth: Dict[str, Any],
    indices: Dict[str, Any],
    sectors: Dict[str, Any],
    signals: Dict[str, Any],
    report_markdown: str = "",
    duration_seconds: float = 0.0,
    error: str = "",
) -> int:
    """
    保存大盘复盘一日记录（同 review_date 走 upsert）。

    Returns:
        记录 ID（新增或更新后）
    """
    with _get_conn() as conn:
        cursor = conn.execute(
            """
            INSERT INTO market_reviews (
                review_date, region, status, summary,
                breadth_json, indices_json, sectors_json, signals_json,
                report_markdown, duration_seconds, error
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(review_date) DO UPDATE SET
                region=excluded.region,
                status=excluded.status,
                summary=excluded.summary,
                breadth_json=excluded.breadth_json,
                indices_json=excluded.indices_json,
                sectors_json=excluded.sectors_json,
                signals_json=excluded.signals_json,
                report_markdown=excluded.report_markdown,
                duration_seconds=excluded.duration_seconds,
                error=excluded.error
            """,
            (
                review_date,
                region,
                status,
                summary,
                json.dumps(breadth, ensure_ascii=False),
                json.dumps(indices, ensure_ascii=False),
                json.dumps(sectors, ensure_ascii=False),
                json.dumps(signals, ensure_ascii=False),
                report_markdown,
                duration_seconds,
                error,
            ),
        )
        if cursor.lastrowid:
            return cursor.lastrowid
        row = conn.execute(
            "SELECT id FROM market_reviews WHERE review_date = ?",
            (review_date,),
        ).fetchone()
        return int(row["id"]) if row else 0


def _row_to_review_dict(row: sqlite3.Row) -> Dict[str, Any]:
    """market_reviews 行 → 标准字典。"""
    return {
        "id": row["id"],
        "review_date": row["review_date"],
        "region": row["region"],
        "status": row["status"],
        "summary": row["summary"],
        "breadth": json.loads(row["breadth_json"] or "{}"),
        "indices": json.loads(row["indices_json"] or "{}"),
        "sectors": json.loads(row["sectors_json"] or "{}"),
        "signals": json.loads(row["signals_json"] or "{}"),
        "report_markdown": row["report_markdown"],
        "duration_seconds": row["duration_seconds"],
        "error": row["error"],
        "created_at": row["created_at"],
    }


def get_market_review(review_date: str) -> Optional[Dict[str, Any]]:
    """按 review_date 获取单日复盘记录。"""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM market_reviews WHERE review_date = ?", (review_date,)
        ).fetchone()
        return _row_to_review_dict(row) if row else None


def get_latest_market_review(region: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """获取最近一次复盘记录（按 review_date DESC）。"""
    with _get_conn() as conn:
        if region:
            row = conn.execute(
                "SELECT * FROM market_reviews WHERE region = ? ORDER BY review_date DESC, id DESC LIMIT 1",
                (region,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM market_reviews ORDER BY review_date DESC, id DESC LIMIT 1"
            ).fetchone()
        return _row_to_review_dict(row) if row else None


def get_market_review_list(
    *,
    page: int = 1,
    page_size: int = 20,
    region: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], int]:
    """分页获取复盘记录列表（按 review_date DESC, id DESC）。"""
    with _get_conn() as conn:
        if region:
            total = conn.execute(
                "SELECT COUNT(*) FROM market_reviews WHERE region = ?", (region,)
            ).fetchone()[0]
            offset = (page - 1) * page_size
            rows = conn.execute(
                """
                SELECT * FROM market_reviews
                WHERE region = ?
                ORDER BY review_date DESC, id DESC
                LIMIT ? OFFSET ?
                """,
                (region, page_size, offset),
            ).fetchall()
        else:
            total = conn.execute("SELECT COUNT(*) FROM market_reviews").fetchone()[0]
            offset = (page - 1) * page_size
            rows = conn.execute(
                """
                SELECT * FROM market_reviews
                ORDER BY review_date DESC, id DESC
                LIMIT ? OFFSET ?
                """,
                (page_size, offset),
            ).fetchall()
        items = [_row_to_review_dict(r) for r in rows]
        return items, total


def delete_market_review(review_date: str) -> bool:
    """按 review_date 删除一次复盘记录。"""
    with _get_conn() as conn:
        cursor = conn.execute(
            "DELETE FROM market_reviews WHERE review_date = ?", (review_date,)
        )
        return cursor.rowcount > 0


# 模块加载时自动初始化表结构
init_db()

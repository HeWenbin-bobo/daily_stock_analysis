# -*- coding: utf-8 -*-
"""
v2 后端 — hot_analysis + market_review 端点
- 复用 update_version/db/history.py（SQLite）
- 复用 update_version/services/market_review_service.py
- 复用主项目的 analyze_stock() 做单股分析
"""
import asyncio
import importlib.util
import json
import logging
import os
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict, Any

# 把 update_version/ 加入 sys.path 以访问根目录的 db/ 和 services/
_V2_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_V2_ROOT) not in sys.path:
    sys.path.insert(0, str(_V2_ROOT))


def _import_from_path(module_name: str, file_path: Path):
    """避免与 backend 自带的 db 包冲突，用 importlib 按路径导入"""
    spec = importlib.util.spec_from_file_location(module_name, str(file_path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod  # 注册到 sys.modules 防再次按包导入
    spec.loader.exec_module(mod)
    return mod


# 显式按路径导入根目录的 db.history（避免被 backend/db 包抢占）
db_history = _import_from_path("v2_root_db_history", _V2_ROOT / "db" / "history.py")
market_review_service = _import_from_path(
    "v2_root_market_review_service", _V2_ROOT / "services" / "market_review_service.py"
)

from fastapi import APIRouter, HTTPException, Query, Request  # noqa: E402

from core import data_source as _ds_errors

logger = logging.getLogger(__name__)
router = APIRouter()

# Web Chat 意图解析的输入上限。真实聊天消息通常 10~30 字，2000 字符已非常宽松；
# 不加限制时 10 万字符的消息也会走完整解析（实测返回 200），配合限流缺失可刷配额。
_WEB_INTENT_MAX_MESSAGE_CHARS = 2000


# 主项目 hot_analysis 模块缓存（★ 修复(M5)：避免每次请求重新 exec_module + 清 sys.modules）
# 旧实现：10+ 调用点每次请求都重新 import api.v1.endpoints.hot_analysis 并 del sys.modules 中的
# v2 api 包。并发请求下 del sys.modules[name] 会让另一个线程正在使用的模块对象被替换，
# 可能引发偶发 AttributeError / ModuleNotFoundError 500；且每次全量 re-exec 的 CPU 开销在并发下放大。
_MAIN_HOT_MOD = None
# ★ 探索期修复(并发)：改用 RLock。`_import_main_hot_analysis()` 会临时删/恢复
#   `sys.modules["api*"]` 并重排 `sys.path`，这是**进程级共享状态**：
#   两个线程同时进入时，一个线程刚删掉 v4 的 api.*、另一个正在 import 主项目链
#   → 可能拿到半初始化的模块或 ModuleNotFoundError（偶发 500，难复现）。
#   之前只有 `_load_main_hot_analysis()` 加锁，而 analyze_single / preview / run
#   三个端点**直接**调 `_import_main_hot_analysis()`，等于完全没保护。
#   现在把锁下沉到 `_import_main_hot_analysis()` 内部；用 RLock 让
#   `_load_main_hot_analysis()` 的"持锁再调用"不会自锁。
_MAIN_HOT_MOD_LOCK = threading.RLock()

# ★ 探索期修复：持有 asyncio.create_task 返回值的强引用。
#   asyncio 事件循环只保存任务的**弱引用**，若调用方不保留引用，
#   任务可能在跑完前被 GC 回收（"Task was destroyed but it is pending"），
#   后台落库 watcher 就静默消失了。done callback 负责移除。
_BACKGROUND_TASKS: set = set()

# ★ Round 19：task_id → (owner_user_id, created_ts)。主项目任务注册表不记归属，
#   v2 侧补一层，status/cancel/stream 按会话收窄。仅记录有会话的任务（本地模式
#   _request_owner 返回 "" 不追踪，保持旧共享行为）。
_TASK_OWNER: Dict[str, tuple] = {}
_TASK_OWNER_MAX = int(os.environ.get("V4_TASK_OWNER_MAX", "10000"))
# 映射条目比任务活得久一点即可（任务 24h 清理；映射 48h 兜底防只增不减）
_TASK_OWNER_TTL = 48 * 3600


def _sweep_task_owner() -> None:
    """惰性清理过期/超量的归属映射，防内存只增不减。"""
    now = time.time()
    expired = [k for k, (_, ts) in _TASK_OWNER.items() if now - ts > _TASK_OWNER_TTL]
    for k in expired:
        _TASK_OWNER.pop(k, None)
    if len(_TASK_OWNER) > _TASK_OWNER_MAX:
        # 超量：按创建时间淘汰最旧的
        for k, _ in sorted(_TASK_OWNER.items(), key=lambda kv: kv[1][1])[: len(_TASK_OWNER) - _TASK_OWNER_MAX]:
            _TASK_OWNER.pop(k, None)


def _check_task_owner(task_id: str, request: Optional[Request]) -> None:
    """已追踪归属的任务，会话身份必须匹配；未追踪的（本地模式/老任务）放行。"""
    entry = _TASK_OWNER.get(task_id)
    if entry is None:
        return  # 未追踪（本地模式或映射被清）→ 不改变旧行为
    owner, _ = entry
    caller = _request_owner(request)
    if caller != owner:
        raise HTTPException(404, f"task {task_id} 不存在")  # 404 不泄露存在性


def _import_main_hot_analysis():
    """一次性 import 主项目 api.v1.endpoints.hot_analysis + schemas。

    ★ 迭代4 修复：原先各调用点"清理 v4 api.* → import 主项目链"后不恢复，
      主项目 api 包从此占住 sys.modules["api"] 坑位，此后任何
      `import api.endpoints_v2`（app.py 懒加载、测试）都会
      ModuleNotFoundError。现在：
      - 快照 v4 的 api.* → 主项目根强制提到 sys.path[0]（原先
        `if not in sys.path: insert(0)` 在主项目根已存在但不在 [0]
        ——如 pytest 注入——时跳过重排，import 仍失败）→ 清 v4 api.* →
        import 主项目链 → finally 恢复 v4 api.*；
      - 主项目子模块（api.v1.*）按全名留在 sys.modules，之后 import 走
        全名缓存命中；全新子模块经父包 __path__（指向主项目）解析，
        与顶层 api 坑位归谁无关。

    ★ 探索期修复(并发)：整个过程在 `_MAIN_HOT_MOD_LOCK` 内执行 ——
      它临时改写 `sys.modules["api*"]` 与 `sys.path`，是进程级共享状态，
      并发调用会让另一线程拿到半初始化的模块（偶发 500）。锁是 RLock，
      因此 `_load_main_hot_analysis()` 持锁再调用这里不会自锁。
    """
    with _MAIN_HOT_MOD_LOCK:
        _MAIN_ROOT = Path(__file__).resolve().parent.parent.parent.parent
        v4_snap = {
            n: m for n, m in sys.modules.items()
            if (n == "api" or n.startswith("api."))
            and "update_version" in str(getattr(m, "__file__", "") or "")
        }
        while str(_MAIN_ROOT) in sys.path:
            sys.path.remove(str(_MAIN_ROOT))
        sys.path.insert(0, str(_MAIN_ROOT))
        for n in list(v4_snap):
            del sys.modules[n]
        try:
            import api.v1.endpoints.hot_analysis as _hot_mod
            import api.v1.schemas.hot_analysis as _schemas_mod
        finally:
            sys.modules.update(v4_snap)
        return _hot_mod, _schemas_mod


def _load_main_hot_analysis():
    """把主项目 api.v1.endpoints.hot_analysis 载入并返回模块（进程内只加载一次）。

    与 analyze_single / preview / run 使用同一套加载机制，结果缓存到
    _MAIN_HOT_MOD，线程锁保证并发安全。
    """
    global _MAIN_HOT_MOD
    if _MAIN_HOT_MOD is not None:
        return _MAIN_HOT_MOD
    with _MAIN_HOT_MOD_LOCK:
        # 双重检查：等待锁期间可能已被其他线程加载
        if _MAIN_HOT_MOD is not None:
            return _MAIN_HOT_MOD
        _MAIN_HOT_MOD = _import_main_hot_analysis()[0]
        return _MAIN_HOT_MOD


# ============================================================================
# 单股分析 + 四榜（复用主项目 analyzer）
# ============================================================================
@router.post("/hot-analysis/analyze-single")
def analyze_single(payload: dict):
    """
    单股分析
    - payload: {code_or_name | code | name, rounds?, simple_report?, llm_timeout_seconds?}
    - 返回: SingleStockResponse 兼容结构
      {status, code, name, analyses, avg_score, final_advice, pass_reason, error}
    """
    code_or_name = payload.get("code_or_name") or payload.get("code") or payload.get("name")
    if not code_or_name:
        raise HTTPException(400, "code_or_name 必填")

    simple_report = payload.get("simple_report", True)
    # ★ Round 11 修复：前端发的是 llm_timeout_seconds / rounds（见 hotAnalysis.ts），
    #   之前读 llm_timeout（默认 30s）导致每轮 30s 超时 → 全部 LLM_TIMEOUT → 空骨架。
    llm_timeout = payload.get("llm_timeout_seconds") or payload.get("llm_timeout") or 180
    rounds = payload.get("rounds") or 3

    try:
        try:
            # ★ 迭代4：统一走 _import_main_hot_analysis（快照/恢复 v4 api.*，
            #   主项目根强制提到 sys.path[0]），不再散落各端点手工手术。
            import importlib
            _hot_mod, _schemas_mod = _import_main_hot_analysis()
            analyze_single_stock = _hot_mod.analyze_single_stock
            SingleStockRequest = _schemas_mod.SingleStockRequest
            req = SingleStockRequest(
                code=code_or_name,
                rounds=rounds,
                simple_report=simple_report,
                llm_timeout_seconds=llm_timeout,
                # ★ 修复：透传轮间间隔（前端 composable 已传，此前端点丢弃
                #   → 用户把轮间间隔调大对单股分析不生效，且每轮之间 0 间隔
                #   快速连续调 LLM 更容易触发限流）
                inter_round_sleep=float(payload.get("inter_round_sleep") or 0.6),
            )
            # analyze_single_stock 是 async，需要在事件循环中跑
            # ★ Round 19 修复(M10)：统一用 asyncio.run() 委托线程执行，
            #   自动创建/关闭 loop（协程抛异常也会正确清理），避免手动 new_event_loop 泄漏
            #   + 旧的 except RuntimeError 分支在 new_event_loop 下永远不会命中（死代码）
            # ★ 探索期修复(超时装饰)：with ThreadPoolExecutor 退出时调 shutdown(wait=True)
            #   → fut.result(timeout) 超时后仍 join 工作线程，端点实际没有释放。
            #   拆成显式 create + shutdown(wait=False)，超时真正返回。
            import concurrent.futures
            ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            try:
                fut = ex.submit(lambda: asyncio.run(analyze_single_stock(req)))
                resp = fut.result(timeout=max(900.0, float(llm_timeout) * 7))
            finally:
                ex.shutdown(wait=False)
            if hasattr(resp, "model_dump"):
                result = resp.model_dump()
            elif hasattr(resp, "dict"):
                result = resp.dict()
            else:
                result = dict(resp)
        except Exception as e:
            logger.warning("Main project analyze_single_stock not available: %s; using mock", e)
            result = {}

        # ★ Round 11 修复：检测"空骨架"返回（sandbox / 网络受限时 pipeline 跑完但
        #   analyses 为空或全部轮次 error）→ 用 mock 行情补一份可读结果。
        #   注意：SingleStockResponse schema 为 {status, code, name, analyses,
        #   avg_score, final_advice, pass_reason, error}——没有 summary/score 字段，
        #   判空必须基于真实 schema，否则会把真实分析结果误判为空并覆盖。
        #   status="failed" 的响应原样透传（前端展示真实错误，如"无法识别代码"）。
        _analyses = result.get("analyses") or []
        _all_errored = bool(_analyses) and all(a.get("error") for a in _analyses)
        _empty_skeleton = result.get("status") != "failed" and (
            not result or not _analyses or _all_errored
        )
        if _empty_skeleton:
            logger.warning(
                "analyze-single returned empty payload for %s (sandbox/offline). Using mock fallback.",
                code_or_name,
            )
            mock_quote = None
            try:
                from core import data_source as _ds
                mock_quote = _ds.fetch_quote_with_fallback(code_or_name)
            except Exception as _mqe:
                logger.warning("mock quote fetch failed: %s", _mqe)
            price = float(mock_quote.get("price", 0)) if mock_quote else 0.0
            chg = float(mock_quote.get("change_pct", 0)) if mock_quote else 0.0
            name = (mock_quote or {}).get("name") or code_or_name
            advice = "持有"
            if chg >= 1.5:
                advice = "可关注"
            elif chg <= -1.5:
                advice = "观望"
            result = {
                "status": "ok",
                "code": code_or_name,
                "name": name,
                "analyses": [],
                "avg_score": max(0, min(100, round(60 + chg * 5, 2))),
                "final_advice": advice,
                "pass_reason": (
                    f"{name}（{code_or_name}）当前价格 ¥{price:.2f}，"
                    f"涨跌幅 {chg:+.2f}%。"
                    "（注：当前为沙箱/离线环境，使用合成数据；如需完整 LLM 分析，"
                    "请确保网络可达 akshare / eastmoney / LLM 服务）"
                ),
                # ★ Round 26：mock 回退也提供汇总操作建议
                "summary": (
                    f"{name}（{code_or_name}）现价 ¥{price:.2f}（{chg:+.2f}%），"
                    f"综合建议：{advice}。"
                    "（当前为离线合成数据，建议在网络可用时重新分析获取完整结论。）"
                ),
                "error": None,
                "price": price,
                "change_pct": chg,
                "industry": (mock_quote or {}).get("industry", ""),
                "source": (mock_quote or {}).get("source", "mock"),
                "offline_fallback": True,
            }
        elif isinstance(result.get("avg_score"), (int, float)):
            # clamp 防止越界
            result["avg_score"] = max(0, min(100, result["avg_score"]))
    except Exception as e:
        logger.exception("analyze-single failed: %s", e)
        raise HTTPException(500, f"分析失败: {_ds_errors.safe_error_text(e)}")
    return result


@router.post("/hot-analysis/preview")
def hot_analysis_preview(payload: dict):
    """四榜预览（不分析，只抓榜）"""
    try:
        # ★ 迭代4：统一走 _import_main_hot_analysis（快照/恢复 v4 api.*，
        #   主项目根强制提到 sys.path[0]）
        import importlib
        _hot_mod, _schemas_mod = _import_main_hot_analysis()
        _Req = _schemas_mod.HotAnalysisPreviewRequest
        # ★ Round 19 修复(C1)：透传前端全部过滤配置，否则 min_score/rounds 等
        #   只按默认值估算 target_count / 耗时，预览数字与真实运行严重不符
        req = _Req(
            hot_list_n=payload.get("hot_list_n", 200),
            max_intersection=payload.get("max_intersection", 30),
            exclude_kechuang=payload.get("exclude_kechuang", True),
            rounds=payload.get("rounds", 3),
            inter_round_sleep=payload.get("inter_round_sleep", 0.6),
            simple_report=payload.get("simple_report", True),
            llm_timeout_seconds=payload.get("llm_timeout_seconds", 180),
            min_score=payload.get("min_score", 60),
            allowed_advice=payload.get("allowed_advice", ["买入", "加仓", "持有"]),
            exclude_keywords=payload.get("exclude_keywords", ["卖出", "减仓"]),
            require_all_rounds=payload.get("require_all_rounds", True),
            max_concurrency=payload.get("max_concurrency", 1),
        )
        try:
            loop = asyncio.new_event_loop()
            try:
                resp = loop.run_until_complete(_hot_mod.preview_hot_analysis(req))
            finally:
                # ★ 探索期修复(fd 泄漏)：run_until_complete 抛异常时原实现跳过
                #   loop.close()，而 new_event_loop() 每次都新建 selector/socketpair，
                #   实测每条未关闭的 loop 泄漏 3 个 fd（epoll + socketpair 两端）。
                loop.close()
        except RuntimeError:
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as ex:
                resp = ex.submit(lambda: asyncio.run(_hot_mod.preview_hot_analysis(req))).result(timeout=120)
        result = resp.dict() if hasattr(resp, "dict") else dict(resp)
        if isinstance(result, dict) and "status" not in result:
            result["status"] = "ok"
        return result
    except Exception as e:
        import traceback
        logger.error("preview FAILED: %s\n%s", e, traceback.format_exc())
        # ★ Round 19 修复(C3)：失败必须返回 status='failed'，前端据此进入错误态
        #   而不是误以为"已预览"、显示 undefined 还可点"确认开始分析"
        return {
            "status": "failed",
            "error": f"preview failed: {type(e).__name__}: {_ds_errors.safe_error_text(e)}",
            "intersection": [],
        }


@router.post("/hot-analysis/run")
def hot_analysis_run(payload: dict, request: Request = None):
    """
    同步运行完整流程（四榜 + 三轮 LLM + 过滤）
    payload 字段：见 README
    ★ Round 4 限流 1/min/IP（非常贵）
    """
    from core import ratelimit
    if request is not None:
        ip = ratelimit.get_client_ip(request)
        allowed, retry = ratelimit.check_limit(ip, "/api/v2/hot-analysis/run")
        if not allowed:
            raise HTTPException(429, f"限流，{retry}s 后重试")
    try:
        # ★ 迭代4：统一走 _import_main_hot_analysis（快照/恢复 v4 api.*，
        #   主项目根强制提到 sys.path[0]）
        _hot_mod, _schemas_mod = _import_main_hot_analysis()
        # ★ 探索期修复(500→400)：同 run-async —— pydantic 校验失败是调用方
        #   传参错误（实测 `{"hot_list_n":[200]}` → 500），应回 400。
        _require_run_intent(payload)
        req = _build_run_request(payload, schema=_schemas_mod.HotAnalysisRunRequest)
        try:
            loop = asyncio.new_event_loop()
            try:
                result = loop.run_until_complete(_hot_mod.run_hot_analysis(req))
            finally:
                # ★ 探索期修复(fd 泄漏)：同上——异常路径必须关闭 loop，
                #   否则每次失败的分析请求泄漏 3 个 fd。
                loop.close()
        except RuntimeError:
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as ex:
                try:
                    result = ex.submit(lambda: asyncio.run(_hot_mod.run_hot_analysis(req))).result(timeout=600)
                except concurrent.futures.TimeoutError:
                    # ★ Round 20 修复(M11)：同步模式超时不返回 500，也不泄漏孤儿线程；
                    #   分析仍在后台跑，提示用户改用 /run-async + SSE 获取实时进度
                    logger.warning("hot-analysis /run timed out after 600s; analysis continues in background")
                    raise HTTPException(
                        504,
                        "同步分析超时（600s）。分析仍在后台继续，请改用 run-async + SSE 查看实时进度",
                    )
        result = result.dict() if hasattr(result, "dict") else dict(result)
        # 写历史
        try:
            db_history.save_analysis_run(
                started_at=datetime.now().isoformat(),
                finished_at=datetime.now().isoformat(),
                duration_seconds=result.get("duration_seconds", result.get("duration", 0)),
                # ★ 迭代2 修复(H4)：用真实结果状态而非硬编码 success（失败任务此前显示为成功）
                status=result.get("status", "success"),
                hot_lists_summary=result.get("hot_lists_summary", {}),
                hot_lists_status=result.get("hot_lists_status", {}),
                hot_lists_notes=result.get("hot_lists_notes", {}),
                raw_intersection_count=result.get("raw_intersection_count", 0),
                filtered_intersection_count=result.get("filtered_intersection_count", 0),
                analyzed_stock_count=result.get("analyzed_stock_count", 0),
                passed_stock_count=result.get("passed_stock_count", 0),
                filter_config=payload,
                results=result.get("results", []),
                filtered_stocks=result.get("filtered_stocks", []),
                # ★ Round 17：同步路径此前丢归属 —— 历史读侧已按 user_id 收窄，
                #   写入端不带身份会让记录永远落进 '' 桶（本人历史查不到）
                user_id=_request_owner(request),
            )
        except Exception as e:
            logger.warning("save_analysis_run failed: %s", e)
        return result
    except ImportError:
        raise HTTPException(503, "hot_list_runner not available")
    except HTTPException:
        # ★ 探索期修复(400 被吞成 500)：内层的 504 超时与 _build_run_request
        #   抛出的 400 都是有意为之的 HTTP 语义，不能被下面的兜底改写成 500
        #   （实测 `{"hot_list_n":[200]}` 返回 500 "运行失败: 400: ..."）。
        raise
    except Exception as e:
        logger.exception("hot-analysis run failed: %s", e)
        raise HTTPException(500, f"运行失败: {_ds_errors.safe_error_text(e)}")


# ============================================================================
# 健康检查 + 对比 + PDF 报告 + 实时行情（★ 本轮补全前端已引用但缺失的端点）
# ============================================================================
@router.get("/hot-analysis/health")
def hot_analysis_health():
    """轻量健康检查：akshare 是否可用"""
    try:
        import akshare as ak  # noqa: F401
        return {"status": "ok", "akshare_available": True, "module": "hot_analysis"}
    except Exception as e:
        # ★ 迭代4 修复：不返回 str(e) 原文（可能含路径/Python 版本等内部信息），只返回异常类型
        return {"status": "degraded", "akshare_available": False, "error": type(e).__name__, "module": "hot_analysis"}


@router.post("/hot-analysis/compare")
def hot_analysis_compare(payload: dict, request: Request = None):
    """对比两次分析记录（run_id_1 / run_id_2），基于 v2 自己的历史库。"""
    run_id_1 = payload.get("run_id_1")
    run_id_2 = payload.get("run_id_2")
    if not run_id_1 or not run_id_2:
        raise HTTPException(400, "run_id_1 + run_id_2 必填")
    # ★ Round 19 修复(M6)：run_id 类型校验，非法值返回 400 而非 500
    try:
        id_1 = int(run_id_1)
        id_2 = int(run_id_2)
    except (TypeError, ValueError):
        raise HTTPException(400, "run_id_1 / run_id_2 必须是整数")
    # ★ Round 17：对比端点此前不按归属收窄 —— 已知他人 run_id 即可读其完整结果。
    #   用 None（无会话 → 全部）保持本地模式行为；有会话时收窄到本人。
    _uid = _owner_scope_or_none(request)
    run1 = db_history.get_analysis_run(id_1, user_id=_uid)
    run2 = db_history.get_analysis_run(id_2, user_id=_uid)
    if not run1:
        raise HTTPException(404, f"记录 {run_id_1} 不存在")
    if not run2:
        raise HTTPException(404, f"记录 {run_id_2} 不存在")
    codes1 = {r["code"] for r in run1.get("results", [])}
    codes2 = {r["code"] for r in run2.get("results", [])}
    new_stocks = sorted(codes2 - codes1)
    removed_stocks = sorted(codes1 - codes2)
    results1_map = {r["code"]: r for r in run1.get("results", [])}
    results2_map = {r["code"]: r for r in run2.get("results", [])}
    score_changes = []
    for code in sorted(codes1 & codes2):
        r1 = results1_map[code]
        r2 = results2_map[code]
        if r1.get("avg_score") != r2.get("avg_score") or r1.get("final_advice") != r2.get("final_advice"):
            score_changes.append({
                "code": code,
                "name": r2.get("name", code),
                "old_score": r1.get("avg_score", 0),
                "new_score": r2.get("avg_score", 0),
                "old_advice": r1.get("final_advice", ""),
                "new_advice": r2.get("final_advice", ""),
            })
    return {
        "run_1": run1,
        "run_2": run2,
        "new_stocks": new_stocks,
        "removed_stocks": removed_stocks,
        "score_changes": score_changes,
    }


@router.post("/hot-analysis/pdf-report")
async def hot_analysis_pdf_report(payload: dict = {}, request: Request = None):
    """生成 PDF 分析报告（run_id 可选；默认最新一次分析）。

    复用主项目 _generate_pdf（reportlab + 中文字体注册），但数据取自 v2 历史库。
    """
    run_id = payload.get("run_id")
    if run_id:
        # ★ 迭代5 修复(H7)：run_id 类型校验，非数字返回 400 而非 500
        try:
            run_id = int(run_id)
        except (TypeError, ValueError):
            raise HTTPException(400, "run_id 必须是整数")
        run = db_history.get_analysis_run(run_id, user_id=_owner_scope_or_none(request))
    else:
        items, _total = db_history.get_analysis_history(
            page=1, page_size=1, user_id=_owner_scope_or_none(request)
        )
        run = items[0] if items else None
    if not run:
        return {"status": "error", "error": "没有可用的分析记录"}
    try:
        _hot_mod = _load_main_hot_analysis()
        pdf_bytes = await asyncio.to_thread(_hot_mod._generate_pdf, run)
        import base64
        pdf_b64 = base64.b64encode(pdf_bytes).decode("utf-8")
        return {
            "status": "ok",
            "filename": f"hot-analysis-{run['id']}.pdf",
            "pdf_base64": pdf_b64,
            "size_bytes": len(pdf_bytes),
        }
    except ImportError:
        return {"status": "error", "error": "PDF 生成需要 reportlab 库，请运行: pip install reportlab"}
    except Exception as e:
        logger.exception("PDF 报告生成失败")
        return {"status": "error", "error": str(e)[:300]}


@router.get("/hot-analysis/market-data")
async def hot_analysis_market_data(codes: str = Query("", max_length=600)):
    """获取个股实时行情（逗号分隔，最多 50 个；走扩展的批量+缓存链路）

    数量上限之外还要限总长度：50 个「代码」若每个都是几千字符，同样会把
    巨量输入拼进上游 URL。正常 50 个 10 位代码约 550 字符，600 足够宽松。
    """
    code_list = [c.strip() for c in codes.split(",") if c.strip()] if codes else []
    if not code_list:
        return {"items": [], "updated_at": datetime.now().isoformat()}
    if len(code_list) > 50:
        raise HTTPException(400, f"单次最多 50 个代码，实际 {len(code_list)} 个")
    oversized = [c for c in code_list if len(c) > 32]
    if oversized:
        raise HTTPException(400, "代码过长（单个上限 32 字符）")
    # ★ 本轮修复(18-22s 慢请求)：原来直接调主项目 `_fetch_market_data`，
    #   它逐只串行拉行情且**无缓存** —— 实测单只票就要 18~22 秒（日志里
    #   那 70 步 akshare 进度条就是它）。前端 30s 超时只剩 8s 余量，网络稍慢
    #   就超时降级成 "-"，用户以为没数据。
    #   改用扩展自己的 `fetch_quotes_bulk`：并发 + 60s 内存缓存 + 总预算。
    from core import data_source as _ds

    quotes = await asyncio.to_thread(
        _ds.fetch_quotes_bulk, code_list, parallel=True, budget_seconds=20.0
    )
    # 返回的 code 必须带市场前缀（sh600519 / sz000001 / bj920000）——
    # 这是 `/market-data` 的既有契约，前端 WatchlistView 依赖
    # `code.replace(/^[a-zA-Z]+/, '')` 去匹配纯数字代码。
    _PREFIX = {
        "5": "sh", "6": "sh", "7": "sh",
        "0": "sz", "3": "sz", "1": "sz", "2": "sz",
        "4": "bj", "8": "bj", "9": "bj",
    }

    def _with_prefix(code: str) -> str:
        c = (code or "").strip()
        if c.lower().startswith(("sh", "sz", "bj")):
            return c.lower()
        if c.isdigit() and len(c) == 6 and c[0] in _PREFIX:
            return f"{_PREFIX[c[0]]}{c}"
        return c

    items = []
    any_mock = False
    for code in code_list:
        q = quotes.get(code)
        if not isinstance(q, dict):
            continue
        # 合成行情必须让调用方看见：mock 的 name 是「模拟{code}」、price 是随机值，
        # 若原样当真实价格返回，前端会显示一个根本不存在的报价（实测「茅台 22.47 元」）。
        is_mock = bool(q.get("source") == "mock") or _ds.is_mock_payload(q)
        if is_mock:
            any_mock = True
        items.append({
            "code": _with_prefix(q.get("code") or code),
            "name": q.get("name") or "",
            "is_mock": is_mock,
            "degrade_reason": (q.get("degrade_reason") or ""),
            "price": q.get("price"),
            "change_pct": q.get("change_pct"),
            "volume": q.get("volume"),
            "turnover": q.get("amount"),
            "high": q.get("high"),
            "low": q.get("low"),
            "open": q.get("open"),
            "market_cap": 0,
        })
    resp: Dict[str, Any] = {"items": items, "updated_at": datetime.now().isoformat()}
    if any_mock:
        # 空数据源时前端必须能提示「这是合成数据」，否则用户会把随机价当真
        resp["is_mock"] = True
        # 端点走 asyncio.to_thread，ContextVar 在里面写不到调用方 ——
        # 改用 quote 自带的 degrade_reason（在 worker 里已经带上）。
        reasons = sorted({
            str(it.get("degrade_reason"))
            for it in items if it.get("degrade_reason")
        })
        resp["mock_reason"] = "; ".join(reasons) or _ds.last_source_error() or "数据源不可用"
    return resp


# ============================================================================
# 异步任务 + SSE 进度推送
# ★ Round 15 重构：委托主项目 api.v1.endpoints.hot_analysis 的 async 任务机制
#   （run_async_analysis + progress_queue + stream_analysis_progress + cancel_analysis_task）
#   旧 v2 自建 _TASKS/_run() 在整个管线期间不推进度 → 前端进度条恒 0% "抓榜中"，
#   用户看到"前端在跑但实际没进展"。主项目自带真实进度（phase/total/completed/current_stock）。
# ============================================================================

def _main_task(task_id: str):
    """从主项目 _tasks 注册表取任务 dict；取不到返回 None。"""
    try:
        _hot_mod = _load_main_hot_analysis()
        return _hot_mod._tasks.get(task_id)
    except Exception:
        return None


def _require_run_intent(payload: dict) -> None:
    """拒绝"没有任何分析意图"的请求，避免空 body 触发昂贵的四榜+LLM 任务。

    ★ 探索模式修复：``POST /hot-analysis/run`` 收到 ``{}`` 时，所有字段都会套
      默认值（hot_list_n=200、rounds=3），然后真的开始抓四榜并跑多轮 LLM。
      一次误调用就会消耗数分钟上游配额，而调用方得不到"你没传参数"的反馈。

    判定"有意图"：显式给了 ``hot_list_n`` 或 ``rounds``，或给了非空 ``stock_list``。
    只带 UI 噪音字段（simple_report / inter_round_sleep 等）不算。
    """
    if not isinstance(payload, dict):
        raise HTTPException(400, "请求体必须是 JSON 对象")
    if "hot_list_n" in payload or "rounds" in payload:
        return
    stocks = payload.get("stock_list")
    if isinstance(stocks, list) and any(isinstance(x, str) and x.strip() for x in stocks):
        return
    raise HTTPException(
        400,
        "缺少分析参数：请至少提供 hot_list_n 或 rounds，或提供非空 stock_list；"
        "空请求不会启动分析（避免误触发耗时的四榜抓取与多轮 LLM 调用）",
    )


def _build_run_request(src: dict, *, schema: Any = None) -> Any:
    """从 payload/config 构造主项目的 HotAnalysisRunRequest。

    ★ 探索期修复(500)：`_RunReq(...)` 是 pydantic 模型，字段类型/范围不合法时
      抛 `ValidationError`。调用点都在 `except Exception` 里兜成 500 ——
      实测 `{"hot_list_n":[200]}` 返回 500 "启动失败"。参数错必须是 400，
      否则用户永远不知道是自己传错了。

    schema: 可显式传入已加载的 HotAnalysisRunRequest（`_import_main_hot_analysis`
      拿到的那个），省略时按常规 import 取。
    """
    if schema is None:
        from api.v1.schemas.hot_analysis import HotAnalysisRunRequest as schema

    assert isinstance(src, dict), "payload must be a dict"
    try:
        return schema(
            hot_list_n=src.get("hot_list_n", 200),
            max_intersection=src.get("max_intersection", 10),
            exclude_kechuang=src.get("exclude_kechuang", True),
            rounds=src.get("rounds", 3),
            max_runtime_seconds=src.get("max_runtime_seconds", 600),
            inter_round_sleep=src.get("inter_round_sleep", 0.6),
            simple_report=src.get("simple_report", True),
            llm_timeout_seconds=src.get("llm_timeout_seconds", 180),
            min_score=src.get("min_score", 60),
            allowed_advice=src.get("allowed_advice", ["买入", "加仓", "持有"]),
            exclude_keywords=src.get("exclude_keywords", ["卖出", "减仓"]),
            require_all_rounds=src.get("require_all_rounds", True),
            max_concurrency=src.get("max_concurrency", 1),
        )
    except Exception as exc:
        # pydantic 的 ValidationError 消息对用户可读性尚可（含字段名与原因）
        detail = str(exc)
        if len(detail) > 400:
            detail = detail[:400] + "…"
        raise HTTPException(400, f"分析参数不合法: {detail}")


# ★ 探索期修复：后台分析任务此前**没有并发上限**。
#   限流是 3 次/分钟/IP，但换 IP / 多用户即可累积；而每个任务最长可跑
#   max_runtime_seconds（默认 10800s = 3h，上限 200000s ≈ 55h），
#   每个任务会占线程池 + LLM 配额 + 内存，容器限额 2G 下几个长任务就能压垮。
#   这里按主项目 `_tasks` 里 status == "running" 的条目计数
#   （主项目只把 running 用作非终态；终态是 ok/timeout/cancelled/failed/completed）。
_MAX_CONCURRENT_ANALYSES = int(os.environ.get("V4_MAX_CONCURRENT_ANALYSES", "3"))
# 统计时忽略"刚被放弃但还没被 GC"的僵尸任务：超过这个时长仍未终结说明卡死，
# 不应长期占住并发名额（主项目自己的 _cleanup_old_tasks 是 24h，太久了）。
_RUNNING_TASK_STALE_SECONDS = float(os.environ.get("V4_RUNNING_TASK_STALE_SECONDS", "21600"))


def _running_analysis_count(_hot_mod) -> int:
    """当前仍在跑的分析任务数（跳过明显卡死的僵尸条目）。"""
    try:
        tasks = list(_hot_mod._tasks.values())
    except Exception:
        return 0
    now = time.time()
    running = 0
    for t in tasks:
        if not isinstance(t, dict) or t.get("status") != "running":
            continue
        created = t.get("_created_ts")
        if created and (now - created) > _RUNNING_TASK_STALE_SECONDS:
            continue
        running += 1
    return running


def _persist_async_result(task_id: str, result: dict, user_id: str = "") -> None:
    """主项目 async 任务完成/取消时，把结果落库到 v2 历史库（与 /run 同步一致）。

    ★ 本轮修复(M3)：失败必须可观测 —— 之前 except 仅 logger.warning 把异常吞掉，
      用户在前端看到"分析完成"，但历史库没记录、且 SSE 早已断开，彻底失去结果。
      现在改为 logger.exception 保留 traceback，并在任务字典上记录 persist_failed / persist_error，
      /hot-analysis/tasks/{task_id} 返回会带上字段供前端感知"分析成功但归档失败"。
    """
    try:
        if not isinstance(result, dict) or not result:
            return
        # ★ 本轮修复：started_at 可能为 None（主项目异常路径 result 仅含 status/error），
        #   schema 是 NOT NULL；优先用任务字典里的 started_at（init 时一定 set），
        #   再退回 result 字段，最后才用 now —— 三级兜底确保 INSERT 不撞 NOT NULL。
        task = _main_task(task_id) or {}
        started_at = (
            result.get("started_at")
            or task.get("started_at")
            or datetime.now().isoformat()
        )
        db_history.save_analysis_run(
            started_at=started_at,
            finished_at=result.get("finished_at", datetime.now().isoformat()),
            duration_seconds=result.get("duration_seconds", 0),
            status=result.get("status", "ok"),
            hot_lists_summary=result.get("hot_lists_summary", {}),
            hot_lists_status=result.get("hot_lists_status", {}),
            hot_lists_notes=result.get("hot_lists_notes", {}),
            raw_intersection_count=result.get("raw_intersection_count", 0),
            filtered_intersection_count=result.get("filtered_intersection_count", 0),
            analyzed_stock_count=result.get("analyzed_stock_count", 0),
            passed_stock_count=result.get("passed_stock_count", 0),
            filter_config=result.get("filter_config", {}),
            results=result.get("results", []),
            # ★ 迭代1：async 结果持久化 filtered_stocks（"未通过过滤"历史不丢失）
            filtered_stocks=result.get("filtered_stocks", []),
            # ★ Round 17：async 路径此前丢归属（后台 watcher 拿不到 request，
            #   身份随 watcher 参数传入）
            user_id=user_id or "",
        )
    except Exception as e:
        # ★ 本轮修复：traceback 必须保留；写回任务字典让前端 GET /tasks/{task_id} 可见
        logger.exception("[async-persist] task %s save failed: %s", task_id, e)
        try:
            _hot_mod = _load_main_hot_analysis()
            t = _hot_mod._tasks.get(task_id)
            if t is not None:
                t["persist_failed"] = True
                t["persist_error"] = f"{type(e).__name__}: {_ds_errors.safe_error_text(e)}"
        except Exception as inner_e:
            logger.warning("[async-persist] task %s write-back failed: %s", task_id, inner_e)


async def _watch_main_task_persist(task_id: str, timeout: float = 5400, user_id: str = "") -> None:
    """轮询主项目任务直到终态，然后落库到 v2（SSE 客户端中途断开的兜底）。"""
    try:
        deadline = time.time() + timeout
        while time.time() < deadline:
            task = _main_task(task_id)
            if task is None:
                return
            if task.get("phase") == "completed" or task.get("status") in ("ok", "failed", "cancelled", "timeout"):
                result = task.get("result")
                if isinstance(result, dict):
                    _persist_async_result(task_id, result, user_id=user_id)
                return
            await asyncio.sleep(3)
    except Exception as e:
        logger.warning("[async-watch] task %s persist failed: %s", task_id, e)


@router.post("/hot-analysis/run-async")
async def hot_analysis_run_async(payload: dict, request: Request = None):
    """异步任务（返回 task_id）★ 委托主项目 run_async_analysis（真实进度推送）"""
    from core import ratelimit
    if request is not None:
        ip = ratelimit.get_client_ip(request)
        allowed, retry = ratelimit.check_limit(ip, "/api/v2/hot-analysis/run-async")
        if not allowed:
            raise HTTPException(429, f"限流，{retry}s 后重试")
    try:
        _hot_mod = _load_main_hot_analysis()
        # ★ 探索期修复(500→400)：见 _build_run_request 的说明
        _require_run_intent(payload)
        req = _build_run_request(payload)
        # ★ 探索期修复：并发上限（见 _running_analysis_count 的注释）。
        running = _running_analysis_count(_hot_mod)
        if running >= _MAX_CONCURRENT_ANALYSES:
            raise HTTPException(
                429,
                f"当前已有 {running} 个分析任务在运行（上限 {_MAX_CONCURRENT_ANALYSES}），请稍后再试",
            )
        resp = await _hot_mod.run_async_analysis(req)
        task_id = resp.get("task_id")
        if task_id:
            # ★ Round 19：记归属——主项目 _tasks 不存 user_id，task_id 虽随机（48bit）
            #   不可枚举，但可能经日志/SSE 泄漏。v2 侧记 task_id→owner，status/cancel/
            #   stream 按会话收窄（无会话的本地模式不追踪，保持旧行为）。
            _owner = _request_owner(request)
            if _owner:
                _TASK_OWNER[task_id] = (_owner, time.time())
                _sweep_task_owner()
            # 后台兜底落库：即使 SSE 客户端中途断开也要写进 v2 历史库
            # ★ 探索期修复：create_task 的返回值必须持有引用 —— asyncio 只保留
            #   弱引用，任务可能在执行完之前被 GC 回收（"Task was destroyed but it
            #   is pending"）。放进模块级集合，done callback 里移除。
            t = asyncio.create_task(
                _watch_main_task_persist(task_id, user_id=_request_owner(request))
            )
            _BACKGROUND_TASKS.add(t)
            t.add_done_callback(_BACKGROUND_TASKS.discard)
        return resp
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("run-async failed: %s", e)
        raise HTTPException(500, f"启动失败: {_ds_errors.safe_error_text(e)}")


@router.get("/hot-analysis/run/{task_id}/stream")
async def hot_analysis_stream(task_id: str, request: Request = None):
    """SSE 进度推送（★ 委托主项目 progress_queue；complete/partial 时落库到 v2）"""
    from fastapi.responses import StreamingResponse
    _hot_mod = _load_main_hot_analysis()
    # ★ Round 19：归属收窄（SSE 推送的 result 含 LLM 私有分析）
    _check_task_owner(task_id, request)
    task = _hot_mod._tasks.get(task_id)
    if not task:
        raise HTTPException(404, f"task {task_id} 不存在")
    queue: asyncio.Queue = task["progress_queue"]

    async def event_gen():
        try:
            # ★ Round 19 修复(M1)：任务已终态【且队列已空】时，直接回放 result 并结束，
            #   否则新连上的 SSE 客户端只会每 25s 收到心跳、永不结束（断线重连场景挂死）。
            #   注意必须判 queue.empty()：若队列里还有未消费的 partial/done 事件（如测试
            #   注入的假任务、或任务刚完成事件还没被消费），仍要正常消费，不能提前 return。
            queue = task["progress_queue"]
            if queue.empty() and (
                task.get("phase") == "completed"
                or task.get("status") in ("ok", "failed", "cancelled", "timeout")
            ):
                result = task.get("result")
                if isinstance(result, dict):
                    yield f"event: complete\ndata: {json.dumps(result, default=str, ensure_ascii=False)}\n\n"
                return
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=25)
                except asyncio.TimeoutError:
                    # 心跳（25s：避免 corporate proxy idle-timeout 杀掉 EventSource）
                    yield "event: heartbeat\ndata: {}\n\n"
                    continue
                if event.get("type") == "done":
                    break
                event_type = event.get("type", "progress")
                data = event.get("data", {})
                # ★ Round 15：落库统一由 run-async 后台 _watch_main_task_persist 负责，
                #   这里只转发，避免 SSE 与 watcher 双写产生重复历史记录
                yield f"event: {event_type}\ndata: {json.dumps(data, default=str, ensure_ascii=False)}\n\n"
        except asyncio.CancelledError:
            # 客户端断开
            logger.debug("SSE client disconnected for task_id=%s", task_id)

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@router.get("/hot-analysis/tasks/{task_id}")
async def hot_analysis_task_status(task_id: str, request: Request = None):
    """轮询查询任务状态（★ 委托主项目 _tasks）"""
    _hot_mod = _load_main_hot_analysis()
    # ★ Round 19：归属收窄（result 含 LLM 私有分析；404 不泄露存在性）
    _check_task_owner(task_id, request)
    task = _hot_mod._tasks.get(task_id)
    if not task:
        raise HTTPException(404, f"task {task_id} 不存在")
    return {
        "task_id": task_id,
        "status": task.get("status"),
        "phase": task.get("phase"),
        "total_stocks": task.get("total_stocks", 0),
        "completed_stocks": task.get("completed_stocks", 0),
        "current_stock": task.get("current_stock", ""),
        "current_round": task.get("current_round", 0),
        "passed_count": task.get("passed_count", 0),
        "error": task.get("error"),
        "started_at": task.get("started_at"),
        "elapsed_seconds": task.get("elapsed_seconds", 0.0),
        "result": task.get("result"),
        # ★ 本轮修复(M3)：分析完成但落库失败时透传给前端，避免"假成功"
        "persist_failed": task.get("persist_failed", False),
        "persist_error": task.get("persist_error"),
    }


@router.post("/hot-analysis/run/{task_id}/cancel")
async def hot_analysis_task_cancel(task_id: str, request: Request = None):
    """取消后台任务（★ 委托主项目 cancel_analysis_task）"""
    # ★ Round 19：归属收窄（知道 task_id 即可取消他人任务 → 拒绝）
    _check_task_owner(task_id, request)
    try:
        _hot_mod = _load_main_hot_analysis()
        resp = await _hot_mod.cancel_analysis_task(task_id)
        if resp.get("status") == "not_found":
            raise HTTPException(404, f"task {task_id} 不存在")
        return resp
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("cancel failed: %s", e)
        raise HTTPException(500, f"取消失败: {_ds_errors.safe_error_text(e)}")


# ============================================================================
# 历史 + 自选 + 模板 + 定时任务
# ============================================================================
# ★ 探索期修复：SQLite 的 INTEGER 是 64 位有符号。`page=10**21` 会让
#   `(page-1)*page_size` 溢出，sqlite3 抛 `OverflowError: Python int too large
#   to convert to SQLite INTEGER` → 端点 500（实测）。
#   任何传进 SQL 的整数参数都要先夹到这个范围内。
_SQLITE_INT_MAX = 2**63 - 1


def _clamp_sql_int(value: int, field: str, *, low: int = 1) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise HTTPException(400, f"{field} 必须是整数")
    if n < low or n > _SQLITE_INT_MAX:
        raise HTTPException(400, f"{field} 超出范围（{low}~{_SQLITE_INT_MAX}）")
    return n


@router.get("/hot-analysis/history")
def hot_analysis_history(limit: int = Query(50, ge=1, le=200), offset: int = 0,
                        page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200),
                        request: Request = None):
    # 兼容两种调用：limit+offset（旧）或 page+page_size（新）
    # ★ Round 19 修复(H3)：旧启发式 (page_size==20 and page==1) 会命中前端默认参数
    #   导致第一页返回 50 条、后续页返回 20 条的分页错乱。
    #   现在仅当显式传了 offset>0 时才走 limit+offset（旧式），否则一律 page/page_size。
    if offset > 0:
        page_size_eff = max(limit, 1)
        page_eff = (offset // page_size_eff) + 1
    else:
        page_size_eff = page_size
        page_eff = page
    # ★ 探索期修复：Pydantic 的 ge=1 不设上限，超大 page 会让 offset 溢出 SQLite
    page_eff = _clamp_sql_int(page_eff, "page")
    if page_eff > 10_000_000:
        # 再大的页码对任何真实数据集都无意义，直接空页比打爆 SQL 好
        return {"items": [], "total": 0, "page": page_eff, "page_size": page_size_eff}
    runs, total = db_history.get_analysis_history(
        page=page_eff, page_size=page_size_eff, user_id=_request_owner(request)
    )
    return {
        "items": runs,
        "total": total,
        "page": page_eff,
        "page_size": page_size_eff,
    }


@router.get("/hot-analysis/history/{run_id}")
def hot_analysis_history_detail(run_id: int, request: Request = None):
    # ★ 探索期修复：超长 run_id 传进 SQL 会抛 OverflowError → 500
    run_id = _clamp_sql_int(run_id, "run_id")
    # 按会话归属过滤：否则任何登录用户枚举 id 就能读他人分析报告
    run = db_history.get_analysis_run(run_id, user_id=_request_owner(request))
    if not run:
        raise HTTPException(404, "run 不存在")
    return run


@router.delete("/hot-analysis/history/{run_id}")
def hot_analysis_history_delete(run_id: int, request: Request = None):
    run_id = _clamp_sql_int(run_id, "run_id")
    # ★ Round 17：删除端点此前不按归属收窄 —— 已知他人 run_id 即可删其历史。
    #   None（无会话 → 全部）保持本地模式；有会话时收窄到本人，404 不泄露存在性。
    if not db_history.delete_analysis_run(run_id, user_id=_owner_scope_or_none(request)):
        raise HTTPException(404, "run 不存在")
    return {"deleted": run_id}


def _request_owner(request: Optional[Request]) -> str:
    """请求归属用户（自选股/历史/模板/定时任务共用）。

    会话身份是唯一来源；无会话（`ADMIN_AUTH_ENABLED=false` 的本地模式）时
    归到 `''` 这个历史遗留桶 —— 与旧版"所有人共用一份"的行为一致，
    而不是把数据错算给某个用户。

    **显式传 `?user_id=` 不足以决定归属**：那正是旧的越权路径。
    """
    if request is None:
        return ""
    principal = getattr(getattr(request, "state", None), "current_user", None)
    if principal is not None:
        return str(getattr(principal, "id", "") or "")
    sid = getattr(getattr(request, "state", None), "user_id", None)
    return str(sid or "")


# 自选股代码：A 股 / 港股 / 美股，允许 .SH/.SZ 后缀。用于挡住超长串与
# SQL 片段这类会在表格、行情请求、导出里继续流通的垃圾输入。
_WATCHLIST_CODE_RE = re.compile(r"[A-Za-z0-9.]{2,16}")
_WATCHLIST_NAME_MAX = 40
_WATCHLIST_NOTES_MAX = 200


@router.get("/hot-analysis/watchlist")
def hot_analysis_watchlist(request: Request = None):
    """当前用户的自选股。

    ★ 本轮修复(横向越权)：此前直接 `get_watchlist()` 返回**全表**，且表里
      根本没有 user_id 列 —— 实测三个账号看到完全相同的一份数据。
    """
    uid = _request_owner(request)
    return {"items": db_history.get_watchlist(uid)}


@router.post("/hot-analysis/watchlist")
def hot_analysis_watchlist_add(payload: dict, request: Request = None):
    code = payload.get("code")
    name = payload.get("name", "")
    notes = payload.get("notes", "")
    if not code:
        raise HTTPException(400, "code 必填")
    # ★ 探索期修复：name/notes 传 list/dict 时 sqlite3 绑定参数抛
    #   ProgrammingError → 500（实测 `{"name": []}`）。这里做类型归一。
    for field, value in (("code", code), ("name", name), ("notes", notes)):
        if value is None:
            continue
        if not isinstance(value, str):
            raise HTTPException(400, f"{field} 必须是字符串")
    # 只校验非空时，190 个 'x' 与 `'; DROP TABLE x; --` 都进得了库（实测），
    # 随后被原样渲染到自选表格、并发给行情接口。绑定参数挡住了注入，但非法
    # 代码在后续每条消费路径上都是垃圾输入，应在入口拒绝。
    code = code.strip()
    if not _WATCHLIST_CODE_RE.fullmatch(code):
        raise HTTPException(400, "code 格式不合法（例：600519 / hk00700 / AAPL）")
    name = (name or "").strip()
    notes = (notes or "").strip()
    if len(name) > _WATCHLIST_NAME_MAX:
        raise HTTPException(400, f"name 过长（上限 {_WATCHLIST_NAME_MAX} 字符）")
    if len(notes) > _WATCHLIST_NOTES_MAX:
        raise HTTPException(400, f"notes 过长（上限 {_WATCHLIST_NOTES_MAX} 字符）")
    wid = db_history.add_to_watchlist(code, name, notes, _request_owner(request))
    return {"watchlist_id": wid}


@router.delete("/hot-analysis/watchlist/{code}")
def hot_analysis_watchlist_remove(code: str, request: Request = None):
    if not db_history.remove_from_watchlist(code, _request_owner(request)):
        raise HTTPException(404, "不在自选股")
    return {"removed": code}


_ANALYSIS_CONFIG_NUMERIC_BOUNDS = {
    "hot_list_n": (20, 1000),
    "max_intersection": (1, 300),
    "rounds": (1, 5),
    "max_runtime_seconds": (30, 200000),
    "inter_round_sleep": (0, 10),
    "llm_timeout_seconds": (30, 600),
    "min_score": (0, 100),
    "max_concurrency": (1, 8),
}


def _validate_analysis_config(config: dict) -> None:
    import math

    for field, (low, high) in _ANALYSIS_CONFIG_NUMERIC_BOUNDS.items():
        if field not in config:
            continue
        try:
            value = float(config[field])
        except (TypeError, ValueError):
            raise HTTPException(400, f"config.{field} 必须是数字")
        if not math.isfinite(value):
            raise HTTPException(400, f"config.{field} 必须是有限数字")
        if value < low or value > high:
            raise HTTPException(400, f"config.{field} 必须在 {low}~{high} 之间，got {value}")


@router.get("/hot-analysis/templates")
def hot_analysis_templates(request: Request = None):
    return {"items": db_history.get_templates(_request_owner(request))}


@router.post("/hot-analysis/templates")
def hot_analysis_templates_save(payload: dict, request: Request = None):
    name = payload.get("name")
    config = payload.get("config", {})
    if not name:
        raise HTTPException(400, "name 必填")
    # ★ 探索期修复(500)：name 直接进 SQLite 绑定参数，list/dict 抛
    #   ProgrammingError（实测 `{"name":[1]}` → 500）。description 同理。
    if not isinstance(name, str) or not name.strip():
        raise HTTPException(400, "name 必须是非空字符串")
    description = payload.get("description", "")
    if description is not None and not isinstance(description, str):
        raise HTTPException(400, "description 必须是字符串")
    if not isinstance(config, dict):
        raise HTTPException(400, "config 必须是对象")
    _validate_analysis_config(config)
    tid = db_history.save_template(
        name.strip(), config, description or "", payload.get("is_default", False),
        user_id=_request_owner(request),
    )
    return {"id": tid}


@router.delete("/hot-analysis/templates/{template_id}")
def hot_analysis_templates_delete(template_id: int, request: Request = None):
    if not db_history.delete_template(template_id, user_id=_request_owner(request)):
        raise HTTPException(404, "template 不存在")
    return {"deleted": template_id}


@router.get("/hot-analysis/scheduled-tasks")
def hot_analysis_scheduled_tasks(request: Request = None):
    return {"items": db_history.get_scheduled_tasks(_request_owner(request))}


@router.post("/hot-analysis/scheduled-tasks")
def hot_analysis_scheduled_tasks_save(payload: dict, request: Request = None):
    name = payload.get("name")
    cron_expr = payload.get("cron_expr")
    config = payload.get("config", {})
    enabled = payload.get("enabled", True)
    task_id = payload.get("task_id")
    if not name or not cron_expr:
        raise HTTPException(400, "name + cron_expr 必填")
    # ★ 探索期修复：name/config 的类型与范围此前完全不校验 —— 实测
    #   `config=[1,2]`（数组）、`config.rounds=-5`、`max_runtime_seconds=1e12`、
    #   name 长 5000 字符全部 200 入库。这些值在真正触发任务时才会炸
    #   （`config.get` 对 list 抛 AttributeError / 负轮次让分析直接空跑），
    #   而用户是在"保存成功"之后很久才收到报错。
    if not isinstance(name, str) or len(name.strip()) > 200:
        raise HTTPException(400, "name 必须是字符串且不超过 200 字符")
    if not isinstance(config, dict):
        raise HTTPException(400, "config 必须是对象")
    # ★ 边界必须与 api/v1/schemas/hot_analysis.py 的 HotAnalysisRunRequest 一致，
    #   否则"保存成功、触发时才 422" —— 用户要等下一个 cron 周期才发现配置无效。
    _validate_analysis_config(config)
    # ★ Round 49 修复：保存前校验 cron 表达式合法性（与 /cron/user-jobs 对齐）。
    #   旧实现无校验 → 非法 cron 静默入库，resync_user_scheduled_tasks 解析失败仅
    #   log warning，任务永不执行且用户无感知（保存时显示成功）。这里用
    #   APScheduler CronTrigger 解析做权威校验，失败返回 400。
    if isinstance(cron_expr, str) and cron_expr.strip():
        try:
            from apscheduler.triggers.cron import CronTrigger
            CronTrigger.from_crontab(cron_expr.strip())
        except Exception as _cron_err:
            raise HTTPException(400, f"cron 表达式无效: {type(_cron_err).__name__}: {_cron_err}")
    else:
        raise HTTPException(400, "cron 表达式格式错误（需非空字符串）")
    try:
        tid = db_history.save_scheduled_task(
            name, cron_expr, config, enabled, task_id, user_id=_request_owner(request)
        )
    except ValueError as e:
        # ★ Round 21：save_scheduled_task 更新不存在的 task_id 时抛 ValueError → 400
        raise HTTPException(400, str(e))
    # ★ Round 20 升级：保存后同步 APScheduler，让定时任务按 cron 自动执行
    try:
        from core import cron as _cron_mod
        _cron_mod.resync_user_scheduled_tasks()
    except Exception as e:
        logger.warning("resync scheduled tasks failed: %s", e)
    return {"id": tid}


def _owner_scope_or_none(request: Optional[Request]) -> Optional[str]:
    """有会话 → 返回归属 user_id（收窄）；无会话（本地模式）→ None（不收窄，保持旧行为）。"""
    if request is not None and getattr(request.state, "current_user", None) is not None:
        return _request_owner(request)
    return None


@router.delete("/hot-analysis/scheduled-tasks/{task_id}")
def hot_analysis_scheduled_tasks_delete(task_id: int, request: Request = None):
    # ★ Round 17：删除端点此前无归属收窄 —— 已知他人 task_id 即可删。
    if not db_history.delete_scheduled_task(task_id, user_id=_owner_scope_or_none(request)):
        raise HTTPException(404, "task 不存在")
    # ★ Round 20 升级：删除后同步 APScheduler
    try:
        from core import cron as _cron_mod
        _cron_mod.resync_user_scheduled_tasks()
    except Exception as e:
        logger.warning("resync scheduled tasks failed: %s", e)
    return {"deleted": task_id}


async def _watch_scheduled_persist(sched_task_id: int, analysis_task_id: str, timeout: float = 7200) -> None:
    """轮询主项目分析任务，终态时落库 v2 + 更新定时任务 last_status。"""
    try:
        deadline = time.time() + timeout
        while time.time() < deadline:
            task = _main_task(analysis_task_id)
            if task is None:
                # ★ 探索期修复(状态永久卡 running)：主项目任务字典被清理或进程重启后
                #   `_main_task` 返回 None。旧实现直接 return，last_status 永远停在
                #   'running'，只有下次重启才会被 reset_stuck_running_tasks 改成
                #   'stale' —— 期间 UI 一直显示"运行中"，用户无法重跑。
                logger.warning(
                    "[sched-watch] analysis task %s vanished; marking scheduled task %s stale",
                    analysis_task_id, sched_task_id,
                )
                db_history.update_task_run(sched_task_id, "stale")
                return
            if task.get("phase") == "completed" or task.get("status") in ("ok", "failed", "cancelled", "timeout"):
                result = task.get("result")
                if isinstance(result, dict):
                    _persist_async_result(analysis_task_id, result)
                    db_history.update_task_run(sched_task_id, result.get("status", "ok"))
                return
            await asyncio.sleep(3)
        # ★ 探索期修复(状态永久卡 running)：轮询超过 timeout 也属于"未完成"，
        #   必须显式落一个终态，否则任务永远显示运行中。
        logger.warning(
            "[sched-watch] analysis task %s exceeded %.0fs; marking scheduled task %s timeout",
            analysis_task_id, timeout, sched_task_id,
        )
        db_history.update_task_run(sched_task_id, "timeout")
    except Exception as e:
        logger.warning("[sched-watch] task %s persist failed: %s", analysis_task_id, e)


def _spawn_scheduled_watcher(sched_task_id: int, analysis_task_id: str) -> None:
    """把定时任务的落库 watcher 放到独立守护线程。

    ★ 修复(H1/H2)：旧实现直接在 async 函数里 asyncio.create_task(_watch_scheduled_persist)。
    手动触发（FastAPI 主 loop）没问题；但 APScheduler 的 _run_user_scheduled_task 创建
    临时 event loop，run_until_complete 返回后立刻 loop.close() → watcher 是 pending task
    被销毁，分析结果永不落库。改为独立线程 + 自带 loop，脱离任何临时 loop 的生命周期。
    """
    import threading

    def _runner():
        try:
            asyncio.run(_watch_scheduled_persist(sched_task_id, analysis_task_id))
        except Exception as e:
            logger.exception("[sched-watch] runner crashed: %s", e)

    threading.Thread(target=_runner, daemon=True, name=f"sched-watch-{sched_task_id}").start()


@router.post("/hot-analysis/scheduled-tasks/{task_id}/run")
async def hot_analysis_scheduled_tasks_run(task_id: int, request: Request = None):
    """手动触发定时任务（★ Round 15：委托主项目 run_async_analysis，非阻塞 + 真实进度）"""
    # ★ Round 17：触发端点此前无归属收窄 —— 已知他人 task_id 即可触发其任务
    #   （消耗对方 LLM 额度 / 以其身份产生分析）。有会话时收窄到本人，404 不泄露存在性。
    task = db_history.get_scheduled_task(task_id, user_id=_owner_scope_or_none(request))
    if not task:
        raise HTTPException(404, "task 不存在")
    config = task.get("config", {}) or {}
    try:
        _hot_mod = _load_main_hot_analysis()
        from api.v1.schemas.hot_analysis import HotAnalysisRunRequest as _RunReq
        req = _RunReq(
            hot_list_n=config.get("hot_list_n", 200),
            max_intersection=config.get("max_intersection", 10),
            exclude_kechuang=config.get("exclude_kechuang", True),
            rounds=config.get("rounds", 3),
            max_runtime_seconds=config.get("max_runtime_seconds", 600),
            inter_round_sleep=config.get("inter_round_sleep", 0.6),
            simple_report=config.get("simple_report", True),
            llm_timeout_seconds=config.get("llm_timeout_seconds", 180),
            min_score=config.get("min_score", 60),
            allowed_advice=config.get("allowed_advice", ["买入", "加仓", "持有"]),
            exclude_keywords=config.get("exclude_keywords", ["卖出", "减仓"]),
            require_all_rounds=config.get("require_all_rounds", True),
            max_concurrency=config.get("max_concurrency", 1),
        )
        resp = await _hot_mod.run_async_analysis(req)
        main_task_id = resp.get("task_id")
        if main_task_id:
            # 后台兜底：完成后落库 v2 + 更新定时任务 last_status（独立线程，防 loop 销毁）
            _spawn_scheduled_watcher(task_id, main_task_id)
        db_history.update_task_run(task_id, "running")
        return {"started": task_id, "analysis_task_id": main_task_id}
    except Exception as e:
        logger.exception("scheduled trigger failed: %s", e)
        db_history.update_task_run(task_id, "error")
        raise HTTPException(500, f"触发失败: {_ds_errors.safe_error_text(e)}")


# ============================================================================
# 大盘复盘（复用 services/market_review_service.py）
# ============================================================================
# 前端历史代码在 /api/v1/hot-analysis/market-review/* 路径下请求大盘复盘
# 这里把 /hot-analysis/market-review/* 全部 alias 到 /market-review/*
# （endpoints_hot.py 同时挂 /api/v1 和 /api/v2 两个前缀，所以两边都生效）

# ---- /hot-analysis/market-review/* 兼容 alias ----
# ★ 重要：先注册具体路径（list / latest / generate / compare / batch），
#   再注册 /{review_date} 通配符，否则 list/latest 等会被当作 review_date。
@router.post("/hot-analysis/market-review/generate")
def market_review_generate_alias_post(payload: dict = {}, request: Request = None):
    # ★ Round 19 修复(后端C1)：alias 必须透传 request，否则限流逻辑（原生函数只认
    #   request 非 None 才生效）被完全跳过 —— 前端实际走的正是这个 alias 路径
    return market_review_generate(payload, request=request)


@router.get("/hot-analysis/market-review")
def market_review_list_alias(limit: int = Query(30, ge=1, le=100), page: int = 1, page_size: int = Query(20, ge=1, le=100), region: Optional[str] = None):
    """兼容 /hot-analysis/market-review（无 /list 后缀）的旧调用"""
    return market_review_list(limit=limit, page=page, page_size=page_size, region=region)


@router.get("/hot-analysis/market-review/list")
def market_review_list_alias2(limit: int = Query(30, ge=1, le=100), page: int = 1, page_size: int = Query(20, ge=1, le=100), region: Optional[str] = None):
    return market_review_list(limit=limit, page=page, page_size=page_size, region=region)


@router.get("/hot-analysis/market-review/latest")
def market_review_latest_alias(region: Optional[str] = None):
    return market_review_latest(region=region)


@router.post("/hot-analysis/market-review/compare")
def market_review_compare_alias(payload: dict):
    return market_review_compare(payload)


@router.get("/hot-analysis/market-review/compare")
def market_review_compare_alias_get(date_a: str, date_b: str):
    """GET 版对比（前端 compareMarketReviews 用 GET + query params）"""
    if date_a == date_b:
        raise HTTPException(400, "date_a 和 date_b 不能相同")
    # ★ 探索期修复(参数未校验)：此前非法日期（"not-a-date"）直接查库，
    #   查不到就报 404「复盘记录 not-a-date 不存在」—— 把"格式错"伪装成
    #   "数据不存在"，调用方无从判断是自己传错还是真的没数据。
    #   与 POST 版和 _safe_review_date 保持一致，格式错一律 400。
    date_a = _safe_review_date(date_a)
    date_b = _safe_review_date(date_b)
    a = db_history.get_market_review(date_a)
    b = db_history.get_market_review(date_b)
    if not a:
        raise HTTPException(404, f"复盘记录 {date_a} 不存在")
    if not b:
        raise HTTPException(404, f"复盘记录 {date_b} 不存在")
    return market_review_service.compare_two_reviews(a, b)


@router.post("/hot-analysis/market-review/batch")
async def market_review_batch_alias(payload: dict, request: Request = None):
    # ★ Round 19 修复(后端C1)：透传 request 使限流生效（同 generate alias）
    # ★ 修复(H6)：market_review_batch 已改 async，alias 必须同步改 async + await，
    #   否则同步 def 返回未执行的 coroutine（batch 永不执行）。
    return await market_review_batch(payload, request=request)


@router.get("/hot-analysis/market-review/{review_date}/export")
def market_review_export_alias(review_date: str):
    return market_review_export(review_date)


def _safe_review_date(review_date: str) -> str:
    """校验并归一化 review_date。

    两道关：
    1. 形状（YYYY-MM-DD）—— 防止被用于注入 header / 文件名（Round 4）；
    2. **真实存在** —— `9999-99-99` / `2026-13-01` 形状合法但日期不存在，
       只做正则会让它们落到「查库查不到 → 404 复盘不存在」，
       把「格式错误」和「那天没数据」混成同一种响应。
    """
    import re
    from datetime import date as _d

    m = re.fullmatch(r"\d{4}-\d{2}-\d{2}", review_date or "")
    if not m:
        raise HTTPException(400, "review_date 必须是 YYYY-MM-DD")
    try:
        _d.fromisoformat(m.group(0))
    except ValueError:
        raise HTTPException(400, "review_date 不是有效日期")
    return m.group(0)


@router.get("/hot-analysis/market-review/{review_date}/pdf")
def market_review_pdf_alias(review_date: str):
    """PDF 导出 — 委托给主项目端点

    ★ 修复：此前 `from api.v1.endpoints.hot_analysis import ...` 直连 import，
      但 backend/api 是 regular package，会遮蔽主项目 api 命名空间 → 在后端
      进程内必然 ImportError → 静默 fallback 成 markdown（用户拿到 .md 却
      以为导出了 PDF）。改用 _load_main_hot_analysis()（与 analyze_single /
      preview / run 同一套按路径加载机制），并把 fallback 缩窄到真正的
      reportlab 缺失场景、加 error 日志，不再静默降级。
    """
    review_date = _safe_review_date(review_date)
    review = db_history.get_market_review(review_date)
    if not review:
        raise HTTPException(404, f"{review_date} 复盘不存在")
    try:
        _hot_mod = _load_main_hot_analysis()
        pdf_bytes = _hot_mod._generate_market_review_pdf(review)
        from fastapi.responses import Response
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename=market_review_{review_date}.pdf"},
        )
    except ImportError as e:
        logger.error("market_review_pdf_alias: reportlab 缺失，无法生成 PDF: %s", e)
        raise HTTPException(500, "PDF 生成需要 reportlab 库，请运行: pip install reportlab")


@router.get("/hot-analysis/market-review/{review_date}")
def market_review_get_alias(review_date: str):
    """按日期取复盘（前端 getMarketReviewByDate 用 GET）"""
    return market_review_get(review_date)


@router.delete("/hot-analysis/market-review/{review_date}")
def market_review_delete_alias(review_date: str, request: Request = None):
    return market_review_delete(review_date, request=request)


# ---- 原生 /market-review/* 路径（保留） ----
# ★ Round 19 升级：大盘复盘生成去重 — 同一 date+region 的并发请求复用进行中的结果，
#   避免多个用户同时点生成 → 重复跑昂贵的全市场 akshare 抓取
_market_review_inflight_lock = threading.Lock()
_market_review_inflight: Dict[tuple, dict] = {}


@router.post("/market-review/generate")
def market_review_generate(payload: dict = {}, request: Request = None):
    """生成大盘复盘（限流 1/min/IP + 同 key 并发去重）"""
    from core import ratelimit
    if request is not None:
        ip = ratelimit.get_client_ip(request)
        allowed, retry = ratelimit.check_limit(ip, "/api/v2/market-review/generate")
        if not allowed:
            raise HTTPException(429, f"限流，{retry}s 后重试")
    review_date = payload.get("review_date")
    region = payload.get("region", "cn")
    # ★ 探索期修复(500)：`key = (review_date, region)` 会把它放进 dict 当键。
    #   list/dict 不可哈希 → TypeError: unhashable type: 'list'（实测
    #   `{"review_date":[1]}` → 500）。这里先要求二者是字符串。
    if review_date is not None:
        if not isinstance(review_date, str) or not review_date.strip():
            raise HTTPException(400, "review_date 必须是 YYYY-MM-DD 字符串")
        review_date = _safe_review_date(review_date.strip())
    if not isinstance(region, str) or not region.strip():
        raise HTTPException(400, "region 必须是非空字符串")
    region = region.strip()
    key = (review_date, region)
    # ★ 本轮修复(M2)：之前 dict 永远空、if key in 恒为 False，去重完全 no-op。
    #   现在持锁期间写入 inflight 标记，finally 保证清理（避免一次异常把 key 永久留在 dict 里
    #   导致该日复盘再也生成不了）。值为元信息字典便于排障。
    with _market_review_inflight_lock:
        if key in _market_review_inflight:
            logger.info("market-review %s already generating, reusing in-flight result", key)
            return {"status": "in_progress", "review_date": review_date, "region": region,
                    "message": "该日复盘正在生成中，请稍后刷新查看"}
        _market_review_inflight[key] = {"started_at": time.time()}
    try:
        import asyncio
        loop = asyncio.new_event_loop()
        try:
            result = loop.run_until_complete(
                asyncio.to_thread(market_review_service.generate_market_review,
                                  review_date=review_date, region=region)
            )
        finally:
            loop.close()
        return result
    except Exception as e:
        logger.exception("market-review generate failed: %s", e)
        raise HTTPException(500, "复盘生成失败，请稍后重试")
    finally:
        # ★ 本轮修复(M2)：finally 保证任何退出路径（成功/异常/将来新增 return）
        #   都清理 inflight 标记，避免一次异常把 key 永久留在 dict 里
        with _market_review_inflight_lock:
            _market_review_inflight.pop(key, None)


@router.get("/market-review/latest")
def market_review_latest(region: Optional[str] = None):
    """最新复盘"""
    review = db_history.get_latest_market_review(region=region)
    if not review:
        raise HTTPException(404, "尚无复盘，请先调用 /market-review/generate")
    return review


@router.get("/market-review/list")
def market_review_list_with_suffix(limit: int = Query(30, ge=1, le=100), page: int = 1, page_size: int = Query(20, ge=1, le=100), region: Optional[str] = None):
    """★ Round 10：显式 /list 路由，必须在 /{review_date} 前声明（否则 {review_date}=list 占位）"""
    return market_review_list(limit=limit, page=page, page_size=page_size, region=region)


@router.get("/market-review")
def _normalize_stored_review(row: dict) -> dict:
    """把历史脏数据在**展示层**纠正，不改库。

    ★ 探索模式修复：``summary`` 是生成时落库的字符串。在评分修复之前生成的
      degraded 记录仍写着「弱势｜30.0/100｜上涨 0 / 下跌 0」——盘面宽度根本没
      抓到，却给出了看空结论。历史页会原样渲染这个字符串，假结论就此永久留存。

    只对「有 breadth 字段且 total=0」的行改写；有真实数据的历史行原样返回。
    """
    if not isinstance(row, dict):
        return row
    breadth = row.get("breadth")
    if not isinstance(breadth, dict):
        return row
    if int(breadth.get("total") or 0) > 0:
        return row

    out = dict(row)
    out["signals"] = {
        "available": False,
        "score": None,
        "tag": "数据不足",
        "advice": "盘面宽度数据不可用（数据源抓取失败），本次不给出方向性结论。",
    }
    out["summary"] = (
        f"数据不足｜盘面宽度不可用"
        f"｜上涨 {breadth.get('advance', 0)} / 下跌 {breadth.get('decline', 0)}"
        f"（status={row.get('status', 'degraded')}）"
    )
    return out


def market_review_list(limit: int = Query(30, ge=1, le=100), page: int = 1, page_size: Optional[int] = Query(None, ge=1, le=100), region: Optional[str] = None):
    """复盘历史列表（兼容 limit 与 page_size 两种命名）

    返回字段与 v1 主项目 MarketReviewListResponse 一致：items + total + page + page_size。
    ★ Round 21 修复(M3)：旧启发式 (page_size != 20 else limit) 会把前端显式传的
      page_size=20 静默替换成 limit=30 → 分页错乱。改为 sentinel：仅当未显式传
      page_size 时才回退到 limit。
    """
    effective_size = page_size if page_size is not None else limit
    items, total = db_history.get_market_review_list(page=page, page_size=effective_size, region=region)
    items = [_normalize_stored_review(it) for it in items]
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": effective_size,
    }


@router.get("/market-review/{review_date}")
def market_review_get(review_date: str):
    """取某日复盘。

    ★ 先校验日期格式：`abc` / `9999-99-99` 是**格式非法**（400），
    不是「该日没有复盘」（404）。同文件的 `/export` `/pdf` 早就这么做了，
    详情端点漏了 —— 用户看到 404 会以为「那天确实没生成过」。
    """
    review_date = _safe_review_date(review_date)
    review = db_history.get_market_review(review_date)
    if not review:
        raise HTTPException(404, f"{review_date} 复盘不存在")
    return _normalize_stored_review(review)


def _require_superadmin_when_auth_enabled(request: Optional[Request], action: str) -> None:
    """Global market reviews are shared by all accounts: deleting one is superadmin-only
    once authentication is enabled. Local (auth-disabled) mode keeps legacy behavior."""
    if request is None:
        return
    principal = getattr(getattr(request, "state", None), "current_user", None)
    if principal is None:
        try:
            from core import shared_auth
            if not shared_auth.is_auth_enabled():
                return
        except Exception:
            pass
        raise HTTPException(401, f"请先登录后{action}")
    if getattr(principal, "role", None) != "superadmin":
        raise HTTPException(403, f"仅超级管理员可以{action}")


@router.delete("/market-review/{review_date}")
def market_review_delete(review_date: str, request: Request = None):
    review_date = _safe_review_date(review_date)
    _require_superadmin_when_auth_enabled(request, "删除大盘复盘")
    if not db_history.delete_market_review(review_date):
        raise HTTPException(404, f"{review_date} 复盘不存在")
    return {"deleted": review_date}


@router.get("/market-review/{review_date}/export")
def market_review_export(review_date: str):
    """导出 markdown"""
    review_date = _safe_review_date(review_date)
    review = db_history.get_market_review(review_date)
    if not review:
        raise HTTPException(404, f"{review_date} 复盘不存在")
    md = market_review_service.export_review_as_markdown(review)
    from fastapi.responses import PlainTextResponse
    return PlainTextResponse(
        content=md,
        media_type="text/markdown",
        headers={"Content-Disposition": f"attachment; filename=market_review_{review_date}.md"},
    )


@router.post("/market-review/compare")
def market_review_compare(payload: dict):
    """两日对比"""
    date_a = payload.get("date_a")
    date_b = payload.get("date_b")
    if not date_a or not date_b:
        raise HTTPException(400, "date_a + date_b 必填")
    a = db_history.get_market_review(date_a)
    b = db_history.get_market_review(date_b)
    if not a or not b:
        raise HTTPException(404, "其中一日不存在")
    return market_review_service.compare_two_reviews(a, b)


@router.post("/market-review/batch")
async def market_review_batch(payload: dict, request: Request = None):
    """批量生成近 N 天（限流 1/10min/IP）

    ★ 修复(H6)：旧实现同步 def 直接调 batch_generate_recent_reviews（分钟级全市场抓取），
    阻塞整个 event loop，所有其他请求排队。改 async + to_thread 委托线程池。
    """
    from core import ratelimit
    if request is not None:
        ip = ratelimit.get_client_ip(request)
        allowed, retry = ratelimit.check_limit(ip, "/api/v2/market-review/batch")
        if not allowed:
            raise HTTPException(429, f"限流，{retry}s 后重试")
    days = payload.get("days", 7)
    region = payload.get("region", "cn")
    persist = payload.get("persist", True)
    # ★ 探索期修复(500)：`days` 会一路传到 range()/timedelta，list 抛
    #   TypeError: 'list' object cannot be interpreted as an integer
    #   （实测 `{"days":[7]}` → 500）。这里在端点层归一。
    if isinstance(days, bool) or isinstance(days, (dict, list, tuple, set)):
        raise HTTPException(400, "days 必须是整数")
    try:
        days = int(days)
    except (TypeError, ValueError):
        raise HTTPException(400, "days 必须是整数")
    # ★ 上限取主项目的同一个值（api/v1/endpoints/hot_analysis.py 里
    #   `days = max(1, min(req.days, 30))`，schema 也是 le=30）。
    #   此前我给的是 1~365 —— 比主项目宽 12 倍，`days=50` 会真的跑 50 次
    #   全市场抓取（实测写出了 50 条复盘记录）。上限必须与业务约束一致。
    if days < 1 or days > 30:
        raise HTTPException(400, "days 必须在 1~30 之间（与主项目一致，避免滥用）")
    return await asyncio.to_thread(
        market_review_service.batch_generate_recent_reviews,
        days=days, region=region, persist=persist,
    )


# ============================================================================
# /health（v2 已有，保留即可）
# ============================================================================


# ============================================================================
# ETF 双动量轮动（复用主项目 src/services/etf_rotation_service）
# ============================================================================
# 当日缓存：as_of 同日重复请求直接复用（抓取 8 年数据 1-3 分钟，避免重复开销）
_etf_cache: Dict[str, Any] = {}
_etf_cache_lock = threading.Lock()


def _etf_today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


@router.post("/etf-rotation/run")
async def run_etf_rotation_endpoint(request: Request, force: bool = False):
    """运行 ETF 轮动：抓取数据 → 最新信号 + 规则回测，返回 markdown 报告与目标持仓。

    配置来自主项目环境变量（ETF_ROTATION_POOL / ETF_ROTATION_SAFE_ASSET / ...）。
    send_notification=False：Web 端触发不重复推送，报告仅返回给调用方。
    ?force=true 跳过当日缓存强制重跑。
    """
    from core import ratelimit
    ip = ratelimit.get_client_ip(request)
    allowed, retry = ratelimit.check_limit(ip, "/api/v2/etf-rotation/run")
    if not allowed:
        raise HTTPException(429, f"限流，{retry}s 后重试")
    if not force:
        with _etf_cache_lock:
            cached = _etf_cache.get("today")
            if cached and cached.get("as_of") == _etf_today():
                return {**cached, "cached": True}

    def _run():
        _MAIN_ROOT = Path(__file__).resolve().parent.parent.parent.parent
        # ★ 探索期修复(并发)：这段临时改写 `sys.path` 与 `sys.modules["src*"]`，
        #   是**进程级共享状态**。此前它完全没加锁，与
        #   `_import_main_hot_analysis()` / `_get_intent_resolver()` 用各自不同的
        #   锁（或压根没有）各改各的 —— 两个线程同时进入时，一个刚 del 掉
        #   src.*、另一个正在 import 主项目链，会拿到半初始化模块或
        #   ModuleNotFoundError（偶发 500，难复现）。
        #   统一用 `_MAIN_HOT_MOD_LOCK`（RLock：允许在已持锁路径内再进入）。
        with _MAIN_HOT_MOD_LOCK:
            v4_snap = {
                n: m for n, m in sys.modules.items()
                if (n == "src" or n.startswith("src."))
                and "update_version" in str(getattr(m, "__file__", "") or "")
            }
            while str(_MAIN_ROOT) in sys.path:
                sys.path.remove(str(_MAIN_ROOT))
            sys.path.insert(0, str(_MAIN_ROOT))
            for n in list(v4_snap):
                del sys.modules[n]
            try:
                from src.config import get_config
                from src.services.etf_rotation_service import run_etf_rotation
                report = run_etf_rotation(get_config(), send_notification=False)
            finally:
                sys.modules.update(v4_snap)
        return report

    try:
        report = await asyncio.to_thread(_run)
    except ValueError as exc:
        raise HTTPException(400, f"配置错误: {exc}")
    except RuntimeError as exc:
        raise HTTPException(502, f"数据获取失败: {exc}")
    except Exception as exc:
        raise HTTPException(500, f"ETF 轮动执行失败: {exc}")

    data = {
        "as_of": f"{report.as_of:%Y-%m-%d}" if report.as_of is not None else None,
        "target_weights": report.target_weights,
        "failed_codes": report.failed_codes,
        "warnings": report.warnings,
        "markdown": report.markdown,
        "cached": False,
    }
    with _etf_cache_lock:
        _etf_cache["today"] = data
    return data


@router.get("/etf-rotation/history")
def etf_rotation_history(limit: int = Query(30, ge=1, le=200)):
    """列出已落盘的 ETF 轮动报告（主项目 reports/etf_rotation_*.md，新→旧）。"""
    reports_dir = Path(__file__).resolve().parent.parent.parent.parent / "reports"
    if not reports_dir.exists():
        return {"reports": []}
    files = sorted(reports_dir.glob("etf_rotation_*.md"), reverse=True)[:limit]
    out = []
    for f in files:
        try:
            out.append({"date": f.stem.replace("etf_rotation_", ""), "file": f.name, "size": f.stat().st_size})
        except OSError:
            continue
    return {"reports": out}


@router.get("/etf-rotation/history/{date}")
def etf_rotation_history_detail(date: str):
    """读取指定日期的 ETF 轮动报告全文。date 形如 20261013。"""
    if not date.isdigit() or len(date) != 8:
        raise HTTPException(400, "date 必须是 8 位数字，如 20261013")
    f = Path(__file__).resolve().parent.parent.parent.parent / "reports" / f"etf_rotation_{date}.md"
    if not f.exists():
        raise HTTPException(404, f"报告不存在: {f.name}")
    try:
        content = f.read_text(encoding="utf-8")
    except Exception as exc:
        raise HTTPException(500, f"读取失败: {exc}")
    return {"date": date, "markdown": content}


# ============================================================================
# Web Chat 意图识别（复用主项目 src/agent/web_intent_resolver）
# ============================================================================
_intent_resolver = None
# ★ 探索期修复(两把锁保护同一份全局状态)：本函数会改写 `sys.path` 与
#   `sys.modules["src*"]`，与 `_import_main_hot_analysis()` / ETF 轮动是
#   同一份**进程级共享状态** —— 但那两处用的是 `_MAIN_HOT_MOD_LOCK`，
#   这里之前用独立的 `_intent_lock`，两把锁互不相干：并发时一个线程
#   正在 import 主项目链，另一个可以同时 del 掉 src.*，照样拿到半初始化
#   模块或 ModuleNotFoundError。
#   统一到 `_MAIN_HOT_MOD_LOCK`（RLock，允许在已持锁路径内重入）。
_intent_lock = _MAIN_HOT_MOD_LOCK


def _get_intent_resolver():
    """进程内单例 WebIntentResolver（带主项目 config → LLM 兜底可用）。"""
    global _intent_resolver
    if _intent_resolver is None:
        with _intent_lock:
            if _intent_resolver is None:
                _MAIN_ROOT = Path(__file__).resolve().parent.parent.parent.parent
                v4_snap = {
                    n: m for n, m in sys.modules.items()
                    if (n == "src" or n.startswith("src.") or n.startswith("data_provider"))
                    and "update_version" in str(getattr(m, "__file__", "") or "")
                }
                while str(_MAIN_ROOT) in sys.path:
                    sys.path.remove(str(_MAIN_ROOT))
                sys.path.insert(0, str(_MAIN_ROOT))
                for n in list(v4_snap):
                    del sys.modules[n]
                try:
                    from src.config import get_config
                    from src.agent.web_intent_resolver import WebIntentResolver
                    _intent_resolver = WebIntentResolver(get_config())
                finally:
                    sys.modules.update(v4_snap)
    return _intent_resolver


def _resolution_to_dict(t) -> dict:
    return {
        "intent": str(t.intent.value) if hasattr(t.intent, "value") else str(t.intent),
        "confidence": t.confidence,
        "source": t.source,
        "stocks": [{"code": s.code, "name": s.name, "market": s.market} for s in t.stocks],
        "sectors": list(t.sectors),
        "candidates": [{"code": s.code, "name": s.name, "market": s.market} for s in t.candidates],
        "unresolved_names": list(t.unresolved_names),
        "unverified_codes": list(t.unverified_codes),
        "needs_confirmation": t.needs_confirmation,
        "reason": t.reason,
        "source_request": t.source_request,
        "inherited_stock_code": t.inherited_stock_code,
    }


@router.post("/web-intent/resolve")
def web_intent_resolve(payload: dict, request: Request = None):
    """解析一条 Web Chat 消息 → 二维任务组列表（组=子消息，组内平权任务）。

    body: {message, session_context?, request_context?}
    session_context: {recent_stocks?, pending_actions?, last_intent?}
    request_context: {current_stock_code?}
    """
    # ★ 探索期修复(限流配置未接线)：core/ratelimit.LIMITS 里早就配了
    #   "/api/v2/web-intent/resolve": (30, 60)，但端点从来没调用过 check_limit ——
    #   配置存在却永不生效。这是个会触发 LLM 的端点，不设限意味着可以无限调用。
    #   实测连打 35 次全部 200（限额 30/min 应该在第 31 次开始 429）。
    from core import ratelimit
    if request is not None:
        ip = ratelimit.get_client_ip(request)
        allowed, retry = ratelimit.check_limit(ip, "/api/v2/web-intent/resolve")
        if not allowed:
            raise HTTPException(429, f"限流，{retry}s 后重试")

    message = payload.get("message")
    if not isinstance(message, str):
        raise HTTPException(400, "message 必填（字符串）")
    # ★ 探索期修复(无长度上限)：message 直接进意图解析（可能触发 LLM）。
    #   实测 10 万字符的消息返回 200 并走完全流程 —— 单条请求就能把极长文本
    #   塞进模型，配合上面的限流缺失可被用来刷配额。
    #   2000 字符远超真实聊天消息（一句话查股 ≈ 10~30 字），足够宽松。
    if len(message) > _WEB_INTENT_MAX_MESSAGE_CHARS:
        raise HTTPException(
            400,
            f"message 过长（{len(message)} 字符），上限 {_WEB_INTENT_MAX_MESSAGE_CHARS}",
        )

    def _run():
        resolver = _get_intent_resolver()
        return resolver.resolve(
            message,
            session_context=payload.get("session_context"),
            request_context=payload.get("request_context"),
        )

    try:
        # sync 端点由 FastAPI 线程池承载，resolve 本身是阻塞计算，直接调用
        groups = _run()
    except Exception as exc:
        raise HTTPException(500, f"意图解析失败: {exc}")

    return {
        "groups": [
            [_resolution_to_dict(t) for t in group]
            for group in groups
        ]
    }

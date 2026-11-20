# -*- coding: utf-8 -*-
"""
update_version FastAPI app
- 启动入口
- ★ Round 4 升级：request_id 中间件、/ready 健康检查、APP_CORS_ORIGINS 强校验
"""
import json
import logging
import os
import sys
import uuid
import time
from pathlib import Path
from typing import Any, Dict
from threading import Lock
from contextlib import asynccontextmanager

# 让 backend/ 作为 Python root
BACKEND_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND_DIR))
from core.storage_paths import configure_extended_storage

configure_extended_storage()

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware

from core.security_headers import SecurityHeadersMiddleware
from core.shared_auth import SharedAuthMiddleware, install_auth_routes
from core import cron as cron_mod
from core import data_source as ds
from api.endpoints_v2 import router as v2_router
from api.endpoints_hot import router as hot_router
from api.endpoints_technical import router as technical_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ★ Round 5：metrics — 进程内轻量计数器（无需引入 prometheus_client）
_metrics: Dict[str, int] = {}
_metrics_lock = Lock()


def _metrics_inc(key: str, n: int = 1) -> None:
    with _metrics_lock:
        _metrics[key] = _metrics.get(key, 0) + n


# ============================================================================
# ★ Round 5 新增：UserIDMiddleware — 统一从 X-User-Id header 读取服务端 user_id
# 取代（叠加）payload["user_id"] 信任。
# 工作模式：
#   - 有 X-User-Id header → 写入 request.state.user_id（信任）
#   - 无 header 时 → request.state.user_id = None（端点应拒绝伪造 user_id 的写请求）
#   - DELETE/PUT 端点可调用 _require_user_match() 强制 server-side user_id 与 payload 一致
# ============================================================================
class UserIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # X-User-Id is not an authentication mechanism. SharedAuthMiddleware
        # establishes the principal; retain the header only in the explicit
        # unauthenticated local-development compatibility mode.
        if not hasattr(request.state, "user_id"):
            request.state.user_id = request.headers.get("X-User-Id") or None
        response = await call_next(request)
        return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：替代 deprecated on_event"""
    # ★ 设置页：启动时应用已保存的 LLM 设置到 os.environ（已设置的环境变量优先不覆盖）
    try:
        from core import llm_settings
        llm_settings.apply_to_environ()
    except Exception as e:
        logger.warning("apply llm_settings on startup failed: %s", e)
    # ★ 检查模式修复：启动时自动跑 DB 迁移——此前表结构靠测试套件建立，
    #   DB 缺失/被清理时（如目录改名事故清空 v2_dev.db）应用启动不会建表，
    #   hot-list 等端点直接 500 no such table。幂等（CREATE IF NOT EXISTS）。
    try:
        from db.migrate import migrate
        n = migrate()
        if n:
            logger.info("startup db migrate: %s tables ensured", n)
    except Exception as e:
        logger.warning("startup db migrate failed: %s", e)
    # ★ Round 19 修复(M7)：cron DB 用绝对路径，避免从仓库根启动时
    #   sqlite:///data/v2_dev.db 相对 CWD 解析到错误位置，导致任务存储与业务 DB 分离
    # ★ 探索期修复(数据损坏事故)：此前硬编码 BACKEND_DIR/data/v2_dev.db，而
    #   db.migrate.DB_PATH 支持 V4_DB_PATH 覆盖 —— 两者不一致时（测试/多实例）
    #   业务表与 APScheduler jobstore 会写进**不同**的库。更糟的是在宿主机跑
    #   pytest 时，这个硬编码路径正好是容器的 bind mount，测试与运行中的容器
    #   并发写同一文件，直接把 v2_dev.db 写坏（database disk image is malformed）。
    #   统一复用 db.migrate 已解析好的 DB_PATH，保证只有一个真相来源。
    from db.migrate import DB_PATH as _DB_PATH
    cron_mod.init(db_path=str(_DB_PATH))
    # ★ Round 20 升级：把 history.db 的 scheduled_tasks（enabled=1）注册进调度器，
    #   让用户"定时任务"真正按 cron 自动执行（此前只存不跑）
    try:
        cron_mod.register_user_scheduled_tasks()
    except Exception as e:
        logger.warning("register user scheduled tasks failed: %s", e)
    # ★ 本轮新增：应用启动补跑当日大盘复盘（若已过 10:00 且当天还没有成功记录）。
    #   异步线程执行，不阻塞启动；任何异常只 log，绝不让应用启动失败。
    try:
        cron_mod.catchup_market_review_on_startup()
    except Exception as e:
        logger.warning("catchup market review on startup failed: %s", e)
    logger.info("update_version started")
    yield
    # ★ Round 20：关闭时取消还在跑的 asyncio 后台任务（run-async 落库 watcher）。
    #   不取消的话进程退出时它们被静默丢弃，进行中的分析结果不落库。
    try:
        from api import endpoints_hot as _eh
        for _t in list(getattr(_eh, "_BACKGROUND_TASKS", ())):
            _t.cancel()
    except Exception as e:
        logger.debug("cancel background tasks on shutdown failed: %s", e)
    cron_mod.shutdown()
    logger.info("update_version stopped")


# ============================================================================
# ★ Round 4 新增：request_id 中间件（便于跨模块日志关联）
# ============================================================================
class RequestIDMiddleware(BaseHTTPMiddleware):
    """注入 X-Request-ID（取自 header 或生成 uuid），写到 request.state 与响应头。

    不引入外部依赖；日志侧可后续用 logging.Filter 把 contextvars 注入。
    """

    async def dispatch(self, request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        request.state.request_id = rid
        start = time.monotonic()
        try:
            response = await call_next(request)
        except Exception as e:
            logger.exception("[rid=%s] unhandled %s %s: %s", rid, request.method, request.url.path, e)
            return JSONResponse(
                status_code=500,
                content={"detail": "internal error", "request_id": rid},
            )
        response.headers["X-Request-ID"] = rid
        elapsed_ms = int((time.monotonic() - start) * 1000)
        # 仅记录慢请求或非 2xx，避免噪音
        if elapsed_ms > 1000 or response.status_code >= 400:
            logger.info(
                "[rid=%s] %s %s -> %s in %dms",
                rid, request.method, request.url.path, response.status_code, elapsed_ms,
            )
        return response


def _resolve_cors_origins() -> list:
    """解析 CORS 来源。

    - 优先级：APP_CORS_ORIGINS 环境变量
    - 默认（开发模式）：['*']
    - APP_ENV=production 时强制 APP_CORS_ORIGINS 已设置；缺省则抛 RuntimeError 拒绝启动
      （★ Round 13：避免生产环境静默放行 CORS=* 的高危配置）
    """
    raw = os.environ.get("APP_CORS_ORIGINS", "*").strip()
    app_env = os.environ.get("APP_ENV", "development").lower()
    if not raw or raw == "*":
        if app_env == "production":
            raise RuntimeError(
                "APP_CORS_ORIGINS must be set in production (拒绝 CORS=* 启动)"
            )
        return ["*"]
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    if not origins:
        return ["*"]
    return origins


def create_app() -> FastAPI:
    app = FastAPI(
        title="update_version API",
        version="2.0.0",
        description="可上线的产品级股票分析平台",
        lifespan=lifespan,
    )

    # 中间件顺序：最后添加的最先执行。
    # 我们希望 CORS 在最外层处理跨域，安全头在所有响应上一致生效，
    # request_id 最早拿到方法/路径/开始时间用于打日志。
    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(UserIDMiddleware)
    app.add_middleware(SharedAuthMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    cors_origins = _resolve_cors_origins()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        # Credentialed CORS is allowed only for explicit origins, never '*'.
        allow_credentials=cors_origins != ["*"],
        # 显式白名单而非 '*'，避免放开不必要的方法/头
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        # ★ Round 19 修复(M4)：放行 X-User-Id，否则跨域部署时携带该头会被 preflight 拒绝，
        #   服务端身份机制(_require_user_match)在跨域下彻底失效
        allow_headers=["Content-Type", "Authorization", "X-Request-ID", "X-Admin-Token", "X-Forwarded-For", "X-User-Id"],
    )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        rid = getattr(request.state, "request_id", "")
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "status_code": exc.status_code, "request_id": rid},
        )

    @app.get("/health")
    def health():
        """轻量探活（liveness）"""
        return {"status": "ok", "service": "update_version", "ts": time.time()}

    @app.get("/ready")
    def ready():
        """就绪检查（readiness）：DB / cron / 数据源健康度

        ★ 探索期修复(fd 泄漏)：旧实现 `conn = get_conn()` 后从不 close。
          sqlite3.Connection 被 GC 跟踪，引用计数为 0 也不会立刻释放 fd
          （实测：容器内 50 次调用后 fd 4→89，只有显式 gc.collect() 才回落）。
          Docker healthcheck 每 30s 打一次这里，加上监控轮询，fd 会持续爬升
          （实测 200 请求后 16→417，空闲 3 分钟不回落）。
          改为 try/finally 显式关闭。
        """
        checks: Dict[str, Any] = {}
        ok = True
        # 1) DB ping
        conn = None
        try:
            from db.migrate import get_conn
            conn = get_conn()
            conn.execute("SELECT 1").fetchone()
            checks["db"] = "ok"
        except Exception as e:
            checks["db"] = f"error: {str(e)[:80]}"
            ok = False
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        # 2) cron scheduler
        try:
            checks["cron"] = "ok" if cron_mod._scheduler else "not_initialized"
            if not cron_mod._scheduler:
                ok = False
        except Exception:
            checks["cron"] = "error"
            ok = False
        # 3) data sources
        try:
            checks["data_sources"] = ds.get_health_report()
        except Exception as e:
            checks["data_sources"] = {"error": str(e)[:80]}
        # 4) cache stats
        try:
            checks["cache"] = ds.cache_stats()
        except Exception:
            pass
        return JSONResponse(
            status_code=200 if ok else 503,
            content={"status": "ok" if ok else "degraded", "checks": checks},
        )

    @app.get("/metrics")
    def metrics():
        """★ Round 5：进程内 metrics（替代 prometheus_client 避免新增依赖）
        暴露内容：
        - cache_*：data_source 缓存命中/未命中/淘汰/命中率
        - llm_request / llm_fallback / llm_mock：LLM 调用次数
        """
        # 合并多来源 metrics
        from core import llm_router as llm_mod
        merged = dict(_metrics)
        merged.update(ds.get_metrics())
        merged.update(llm_mod.get_llm_metrics())
        return JSONResponse(content=merged)

    install_auth_routes(app)

    app.include_router(v2_router, prefix="/api/v2", tags=["v2"])
    app.include_router(hot_router, prefix="/api/v2", tags=["hot"])
    # 技术分析（波峰波谷 / 指标 / AI 解读）—— 从 stock_analysis/v1 移植
    app.include_router(technical_router, prefix="/api/v2", tags=["technical"])
    # 同时挂 /api/v1 别名（前端 /api/v1/hot-analysis/* 兼容路径）
    app.include_router(hot_router, prefix="/api/v1", tags=["v1-compat"])
    # ★ Round 19 修复(H4)：create_share 返回的 share_url=/s/{token} 需根级路由，
    #   放在 /api/v2 前缀之外（v2_router 挂在 /api/v2 下，/s/ 定义在里面会变 /api/v2/s/）。
    #   公开分享预览页：自包含 HTML，社区/SEO 引流可用。
    @app.get("/s/{token}")
    def public_share_page(token: str):
        from modules import community as cm
        from fastapi.responses import HTMLResponse
        from html import escape
        s = cm.resolve_share(token)
        if not s:
            return HTMLResponse(
                """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>分享不存在或已过期</title></head>
<body style="font-family:sans-serif;text-align:center;padding-top:80px;color:#666">
<h2>该分享不存在或已过期</h2><p><a href="/">返回首页</a></p></body></html>""",
                status_code=404,
            )
        # ★ 修复(XSS)：title / resource_id / created / content 全部 html.escape()
        #   旧实现直接 f-string 拼接用户输入，create_share(title='<script>...')
        #   可在公开页执行任意脚本（存储型 XSS）。
        title = escape(str(s.get("title") or "分析报告分享"))
        content = s.get("content") or s.get("resource_type") or ""
        resource_id = escape(str(s.get("resource_id", "")))
        created = escape(str(s.get("created_at", "")))
        rows_html = ""
        if isinstance(content, dict):
            rows_html = "".join(
                f"<tr><td style='padding:6px 12px;border:1px solid #e5e7eb'>{escape(str(k))}</td>"
                f"<td style='padding:6px 12px;border:1px solid #e5e7eb'>{escape(str(v) if not isinstance(v, (dict, list)) else json.dumps(v, ensure_ascii=False)[:200])}</td></tr>"
                for k, v in list(content.items())[:20]
            )
        elif isinstance(content, str) and content:
            rows_html = f"<tr><td colspan='2' style='padding:12px;border:1px solid #e5e7eb;white-space:pre-wrap'>{escape(content[:4000])}</td></tr>"
        return HTMLResponse(f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>{title}</title><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{{font-family:'Segoe UI',system-ui,sans-serif;background:#f8fafc;margin:0}}main{{max-width:720px;margin:32px auto;padding:0 16px}}h1{{font-size:20px}}table{{border-collapse:collapse;width:100%;background:#fff}}td{{font-size:13px;color:#334155}}</style>
</head><body><main><h1>📊 {title}</h1>
<p style="color:#64748b;font-size:13px">资源: {resource_id} · 创建于: {created}</p>
<table>{rows_html}</table>
<p style="color:#94a3b8;font-size:12px;margin-top:24px">由 四榜交集分析 分享</p></main></body></html>""")

    _mount_frontend(app)
    return app


def _mount_frontend(app: FastAPI) -> None:
    """Serve the built Vue SPA when ``frontend/dist`` is present.

    Without this the API can only be consumed through the Vite dev server
    (``npm run dev``), which is not a deployable setup: a container would expose
    the API on one port and need a second server for the UI. Mounting the build
    output here lets one process serve both.

    Missing dist is not an error — local development keeps using Vite, and the
    API stays fully usable on its own. Resolution order:
    ``V4_FRONTEND_DIST`` → ``update_version/frontend/dist``.
    """
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    candidates = []
    override = (os.environ.get("V4_FRONTEND_DIST") or "").strip()
    if override:
        candidates.append(Path(override))
    # app.py -> backend/ -> update_version/
    candidates.append(BACKEND_DIR.parent / "frontend" / "dist")

    dist_dir = next((p for p in candidates if (p / "index.html").is_file()), None)
    if dist_dir is None:
        logger.info("frontend dist not found; serving API only")
        return

    index_file = dist_dir / "index.html"
    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        # check_dir=False keeps app creation working if assets are pruned later.
        app.mount(
            "/assets",
            StaticFiles(directory=str(assets_dir), check_dir=False),
            name="frontend-assets",
        )

    @app.get("/", include_in_schema=False)
    def frontend_index():
        return FileResponse(index_file, media_type="text/html")

    logger.info("serving frontend from %s", dist_dir)


app = create_app()


if __name__ == "__main__":
    import uvicorn

    # 端口可用 V4_PORT 覆盖：容器里与宿主机端口不一定是 8002，
    # compose 需要把它与映射端口对齐。
    # 传 app 对象而不是 "app:app"：后者让 uvicorn 再 import 一次本模块，
    # 与已经在 __main__ 里执行的 create_app() 重复（日志里会出现两条
    # "serving frontend"，异常处理器/静态挂载也注册两遍）。
    uvicorn.run(
        app,
        host=os.environ.get("V4_HOST", "0.0.0.0"),
        port=int(os.environ.get("V4_PORT", "8002")),
        reload=False,
    )

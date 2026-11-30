# 项目进度：update_version 完整测试 + Docker 部署 + 缺陷修复

> 日期：2026-11-22（文档整理 2026-11-30）
> 分支：`feature/docker-deploy-user-login`
> 基线：`770ee0bd`

## 范围

对扩展应用（update_version）执行完整测试与 Docker 实机部署验证。经 code-reviewer 与 security-reviewer 两轮审查，修复 4 HIGH + 5 MEDIUM + 2 LOW + 2 追加安全问题，共 11 项。

## 修复清单

### HIGH（4 项）

| # | 文件 | 问题 | 修复 |
|---|------|------|------|
| 1 | `api/endpoints_hot.py:485` | PDF 报告端点 IDOR：无归属校验，枚举 `run_id` 可读他人分析 | 加 `request: Request` + `_owner_scope_or_none(request)` |
| 2 | `modules/backtest_engine.py:488` | `ema(12) vs ma(20)` 类策略永不触发：循环用 `compare_period` 覆盖了 `period`，左侧序列从未计算 | 改为同时计算 `(indicator,period)` 与 `(compare_indicator,compare_period)` |
| 3 | `modules/hyperopt_engine.py:247` | `_loss_sharpe` 把 `sharpe=0.0`（falsy）判为 `MAX_LOSS`，flat 策略排名劣于稳步亏损 | 改为 `sr is not None` |
| 4 | `modules/hyperopt_engine.py:395,471` | `_save_epoch` 与失败路径 `get_conn().execute()` 未 close，每个 epoch 泄漏 2 个 fd | 改用 `with _conn() as c:` |

### MEDIUM（5 项）

| # | 文件 | 问题 | 修复 |
|---|------|------|------|
| 5 | `modules/backtest_engine.py:618` | 年化收益用 `len(kline)`（含预热段），start_date 场景系统性低估 | `days = max(len(kline) - warmup_bars, 1)` |
| 6 | `modules/backtest_engine.py:613` | 末根 K 线 close=0（停牌/解析失败）时持仓市值归零 | 取最后一个有效收盘价 |
| 7 | `modules/portfolio.py:137` | 行情缺失按成本价估值且无标记；`price=None` 触发 TypeError | 加 `price_stale` 标记 + 显式排除 None/非正数 |
| 8 | `api/endpoints_hot.py:208` | `with ThreadPoolExecutor` 超时后 `shutdown(wait=True)` join 线程，超时无效 | 显式 create + `shutdown(wait=False)` |
| 9 | `modules/alerts_engine.py:394` | `_get_watchlist_symbols` 丢弃 `user_id`，无 symbol_filter 的规则扫 `''` 桶 | 传 `user_id`，用 signature 检测兼容旧签名 |

### LOW + 安全审查追加（4 项）

| # | 文件 | 问题 | 修复 |
|---|------|------|------|
| 10 | `modules/alerts_engine.py:153` | `create_rule` 不校验 `name` 类型 → list/dict 触发 500 | `isinstance(name, str)` → 400 |
| 11 | `modules/alerts_engine.py:701` | 冷却 claim 与 trigger 记录跨两个连接，非原子 | 已知限制（自愈型），记录待后续统一事务化 |
| 12 | `api/endpoints_hot.py:505` | **追加**：PDF 端点「不带 run_id 取最新」分支仍未收窄，IDOR 仍在 | `get_analysis_history` 补 `user_id=` |
| 13 | `modules/alerts_engine.py:410` | **追加**：`except TypeError: 退回无过滤调用` 是 fail-open，内部 bug 会静默拿全表 | `inspect.signature` 检测 + 不支持时 fail-closed 返回空 |

## 验证结果

### 自动化测试

| 套件 | 结果 | 耗时 |
|---|---|---|
| update_version 后端全量 | **1131 passed**, 3 skipped, 1 xfailed | 4m52s |
| 主项目后端全量 | **8507 passed**, 29 skipped, 3 deselected | 25m12s |
| 主项目 auth 子集 | 416 passed, 1 skipped | 1m10s |
| 修复定向回归 | 63 passed（backtest_engine/hyperopt/portfolio/alerts_engine/pdf/analyze/watchlist） | 40s |
| update_version 前端 | `vue-tsc --noEmit && vite build` 通过 | 10s |
| 主项目前端 | `npm run lint`（0 error, 1 既有 warning）+ `npm run build` 通过 | 25s |

### Docker 实机部署

| 验证项 | 结果 | 条件 |
|---|---|---|
| 镜像构建 | 通过 | `dsa-update-version:latest`（compose）与 `dsa-v2:fixed`（手动） |
| 容器健康 | healthy | 启动 30s 内；`/ready` 返回 `db=ok, cron=ok` |
| fd / 内存水位 | 4 fd / 153 MiB | 容器内 `/proc/self/fd`，运行 ~10 分钟后稳定 |
| 大盘复盘 | 生成 + 读回成功 | 2026-11-22，6 个指数 |
| 行情降级链 | akshare 失败 → baostock 兜底成功 | 周末 akshare 不可用（数据源特性） |
| 异动规则类型 | 8 类型，7 可用 | — |
| CRUD 全链路 | 模拟盘账户 / 异动规则 / 回测策略 创建-读取-删除 | 经 `X-User-Id` 与 payload 两种入口 |
| 用户隔离 | user_b 读不到 e2e 用户数据 | 列表端点按会话/payload 收窄 |
| 技术搜索 | 3 条结果（"平安"） | — |
| 定时任务 | 6 个内置任务注册 | APScheduler 持久化 job store |
| compose 部署 | healthy | `docker compose -f update_version/docker-compose.yml up -d` |

## 已知边界

- **周末行情**：akshare 实时行情周末不可用，baostock 兜底可返回，但批量实时行情（`/market-data`）在周末可能返回空数组。这是数据源特性，不是缺陷。
- **K 线**：周末不更新，`/data/kline` 在休市日返回空。
- **未配置凭据的功能**：`webhooks/sign` 需要 `APP_ADMIN_TOKEN`（未配置时 503，属安全护栏）；Finnhub 美股日 K 需 `FINNHUB_API_KEY`（未配置时静默跳过）。
- **`ex.shutdown(wait=False)` 的有界泄漏**：超时后工作线程继续跑到 LLM 调用自然结束。高并发下建议加信号量限流，当前未加。
- **LOW #11 未修**：alerts 冷却 claim 与 trigger 记录跨连接，进程在两步之间崩溃会丢失一次告警（下个冷却窗口自愈）。

## 文件整理（2026-11-30）

| 动作 | 对象 | 原因 |
|---|---|---|
| 归档 | `update_version/LOOP_STATE.md` → `docs/update-version-loop-state-2026-09-04.md` | 已完结的 2026-09-03/04 迭代状态文档，无任何代码引用，留在代码目录会被误认为活配置 |
| 删除 | `data/_probe_new.db`、`data/_probe_wal.db`、`data/test_cron.db`、`data/test_cron2.db`、`data/v2_dev_e2e.db` | 一次性探针/测试残留（均已被 gitignore、未跟踪，但空占磁盘并干扰排障） |
| 删除 | `update_version/data/main;C/`（空目录） | Windows 上 `main;C` 命令行笔误产生的空目录 |
| 同步 | `update_version/frontend/dist/` 三个新产物 + 删除两个旧产物 | `dist/` 按约定入库，重新构建后索引与磁盘曾不一致 |
| 还原 | `.omc/project-memory.json` | 工具自动刷新的时间戳，非人工改动 |

## 回滚方式

- 代码回滚：`git checkout 770ee0bd -- update_version/backend/`
- 文档整理回滚：`git mv docs/update-version-loop-state-2026-09-04.md update_version/LOOP_STATE.md`

## 后续建议

1. 合并前在 CI 跑一次 Docker 构建 + smoke。
2. LOW #11 可后续统一事务化（冷却 claim + trigger 记录用同一连接）。
3. `analyze-single` 的超时路径可加并发信号量，把有界泄漏变成显式 429。

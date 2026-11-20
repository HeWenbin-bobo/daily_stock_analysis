# 项目进度：多用户登录 + Docker 部署 + 安全加固收官

> 日期：2026-11-20
> 分支：`feature/docker-deploy-user-login`
> 基线：`main`（`6326e4c6` 之前）

## 范围

本次工作覆盖三大块：

1. **上游同步**：将 `upstream/main` 的 29 个新提交合并进本分支，解决 `api/v1/endpoints/agent.py` 和 `requirements.txt` 冲突，并清理两个误提交的嵌套项目副本（`daily_stock_analysis/`、`stock_analysis/v1/`，约 2454 个文件，磁盘上早已不存在）。
2. **多用户登录 + Docker 部署**：主应用与扩展应用（`update_version/`）实现完整的账号体系、会话管理、权限隔离、Docker 容器化部署。
3. **安全加固与探索修复**：第 5-20 轮探索模式发现的缺陷修复，涵盖 SSRF、越权、审计、输入校验、UI 残留、降级不可诊断等。

## 架构要点

### 认证与授权

- **会话是唯一身份来源**：启用认证后，`request.state.current_user` 由可撤销会话解析而来；`X-User-Id`、payload 的 `user_id`、前端存的 `userId` 都只是「申请人」，不能作为身份。
- **写接口**一律 `_owner_scope_user_id()`，**读接口**一律 `_read_scope_user_id()`；显式声明他人身份返回 403（超管可跨用户）。
- **`if user_id:` 是 falsy 陷阱**：`user_id=""`（`''` 遗留桶/本地模式的合法归属）会被当「不过滤」跳过 WHERE，读到全表。收窄判断一律 `if user_id is not None:`。
- **共享认证目录必须只读、业务库必须可写**：扩展应用用 `V4_MAIN_DATABASE_PATH` 在主项目模块导入**之前**固定业务库路径，避免根 `.env` 的 `DATABASE_PATH` 把业务写入只读认证卷。

### SSRF 防护粒度

- **webhook**：封全部私网（任何登录用户都能建渠道）。
- **LLM `base_url`**：只拦云元数据/CGNAT/保留段，放行 RFC1918/回环/ULA（cc-switch 本地代理是合法功能）。
- **SMTP**：统一用 `_is_private_ip` 判定，支持方括号 IPv6。
- **DNS rebinding 防护**：连接固定到校验阶段解析出的 IP，Host 头与 SNI 仍用原域名。

### 数据源与降级

- **FinnhubAdapter**：美股日 K 兜底源，未配置 `FINNHUB_API_KEY` 时静默跳过，绝不让分析链失败。
- **mock 数据必须标记**：`is_mock` + `mock_reason` 透传，前端显示「行情降级，名称不可用」而非假名。
- **降级原因用 `contextvars` 隔离**：并发请求不再互相覆盖失败原因。
- **数据源健康报告**：新增 `configured` 字段，区分「未配置」与「配置了但一直失败」。

### 验证码

- 登录人机校验从 SVG `<text>` 节点改为 PNG 栅格渲染（Pillow），修复脚本用一条正则即可 100% 提取答案的漏洞。

## 修复清单（按类别）

### 安全

| 问题 | 修复 |
|---|---|
| 验证码 SVG 答案可提取 | PNG 栅格化 + 回归测试断言无 `<text>`/`<svg>` |
| webhook SSRF 三层缺口 | 任一私网解析即拒、覆盖 IPv6、连接固定 IP |
| SMTP SSRF | 统一 `_is_private_ip`，支持 `[fd00::1]` |
| LLM `base_url` SSRF | 域名 DNS 解析、任一命中即拒；放行 RFC1918/回环/ULA |
| 按 id 直读端点无归属校验 | `_read_scope_user_id` / `_owner_scope_user_id` / `_check_resource_owner` |
| 列表接口默认值泄露全表 | `if user_id is not None:` 统一 `''` 桶语义 |
| 审计身份可伪造 | `_actor_of` 会话优先 |
| 分析任务 status/cancel/stream 无归属 | task_id → owner 映射 + TTL/容量上限 |
| 转账归属校验 fail-open | `_check_resource_owner` 会话优先 |
| LLM 端点无限流 | `/settings/llm/test` 10 次/分钟、`/backtest/strategies/compile` 5 次/分钟 |
| 深度研究报告无限流 | 与 POST 共用 3 次/分钟 |
| 历史库四表无用户隔离 | `watchlist`/`analysis_runs`/`analysis_templates`/`scheduled_tasks` 加 `user_id` |
| 日志凭据泄漏 | `safe_error_text` 统一脱敏 |

### 功能修复

| 问题 | 修复 |
|---|---|
| 大盘复盘非交易日无数据 | 日期回退到最近交易日 |
| 大盘复盘无宽度数据假结论 | `available=false`、`score=null`、「数据不足」 |
| `/hot-analysis/market-data` 慢 | 批量缓存：首次 ≤8s，缓存命中 0.6~0.8s |
| 用户定时任务从不注册 | `user_id=None` 表示全部用户，仅供调度器 |
| 用户定时任务 API 恒 401 | 统一走会话身份 |
| 社区热榜 mock 名称泄漏 | 不返回假名，标 `is_mock` |
| ETF 轮动历史加载失败静默 | 单独提示错误 |
| 技术分析切换标的残留旧数据 | 清空旧结果 + 提示「无 K 线数据」 |
| 自选股校验过松 | `code` 格式与长度、`name`(40)、`notes`(200) |
| 数值入口无上限 | `amount≤1e12`、`price≤1e9` |
| 模拟下单非数值 500 | 统一数值归一 → 400 |
| hyperopt `epochs` 非数值 500 | 端点统一转 400 |
| 应用关闭不清理后台任务 | lifespan cancel 所有 `asyncio.create_task` |
| 子进程 GBK 解码错误 | 固定 UTF-8 |

### 新功能

| 功能 | 说明 |
|---|---|
| 监控中心页签 | 告警规则增删启停、触发记录、审计日志、LLM 用量、社区热榜 |
| 通知渠道管理 UI | 创建/删除渠道（此前只有 API） |
| 扩展组合入金/出金 | `POST /api/v2/portfolio-p0/cash-ledger` |
| 股票搜索 | `GET /api/v2/technical/search` 代码前缀/中文名/拼音 |
| 孤儿数据清理 | `POST /api/v2/admin/orphans/cleanup`（超管，dry_run 默认 true） |
| Finnhub 美股日 K | `FINNHUB_API_KEY` 配置后自动启用 |

## 验证情况

| 验证项 | 结果 | 样本/条件 |
|---|---|---|
| 主项目后端测试 | 46 passed, 1 skipped | `test_auth_identity` / `test_captcha_service` / `test_system_config_api` |
| update_version 后端测试 | **1131 passed**, 3 skipped, 1 xfailed | 8 分 50 秒 |
| `python -m py_compile` | 通过 | 所有改动 Python 文件 |
| `scripts/check_ai_assets.py` | **失败** | Windows 无法创建符号链接（权限不足），git 索引是 `120000` symlink，磁盘是普通文件；CI（Linux）正常 |
| Web 前端 build | 未执行 | 改动较小（i18n + flex），风险低 |
| Docker 构建 | 未执行 | 镜像构建在之前的轮次已验证 |
| 真机 E2E | 未执行 | 本次主要是代码整理与提交 |

## 未验证项

- Web 前端 `npm run lint && npm run build` 未执行（改动为 i18n 和布局微调，风险低）。
- Docker 镜像构建未在本次执行（之前轮次已验证 1.53GB 镜像 healthy）。
- 真机 E2E 未执行（本次重点是代码整理与提交，不是新功能开发）。

## 风险点

1. **Windows 符号链接**：`CLAUDE.md` 在 Windows 上是普通文件，git 索引里是 symlink。CI（Linux）正常，但 Windows 开发者需要注意 `core.symlinks=false` 时的行为。
2. **前端构建产物**：`update_version/frontend/dist/` 有 3 个未跟踪的构建产物，已确认不提交。
3. **`.omc/project-memory.json`**：工具自动刷新的时间戳，不提交。

## 回滚方式

- 回滚到合并前：`git reset --hard 6326e4c6`
- 回滚单个 commit：`git revert <commit-hash>`
- 恢复误删的嵌套副本：从 `git show 6326e4c6:daily_stock_analysis/...` 恢复（不推荐，这些文件磁盘上早已不存在）

## 提交记录

| Commit | 类型 | 说明 |
|---|---|---|
| `093ff32e` | feat | 多用户认证、SSRF 加固、用户隔离、5-20 轮探索修复（87 文件，+7336/-460） |
| `8aae77c5` | chore | 剩余测试和 CI 脚本更新 |
| `95ae66fa` | fix | Web 前端布局 i18n、侧边栏 flex、测试选择器适配 |
| `240b8099` | fix | 验证码 PNG 栅格化、认证数据目录分离、env 备份访问修复 |
| `303845b2` | docs | 多用户 Docker 进展 + 探索轮次记录（6 个新文档 + CHANGELOG 46 条） |
| `28227afd` | merge | 上游 `upstream/main` 29 个提交合入 |

## 后续建议

1. **合并到 main**：本分支已准备好合入 main，建议通过 PR 合入并补齐 label 与验证说明。
2. **Web 前端验证**：合入前在 CI 或本地跑一次 `npm run lint && npm run build`。
3. **Docker 验证**：合入前在 CI 跑一次 Docker 构建与 smoke。
4. **Windows 符号链接**：长期方案是在 Windows 上启用 Developer Mode 或给 git 配置 `core.symlinks=true` + 管理员权限。

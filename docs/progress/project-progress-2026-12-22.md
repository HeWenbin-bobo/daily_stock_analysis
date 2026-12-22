# 项目进度：用户系统升级（真多租户）+ 扩展应用 Docker 探索（2026-12-22）

> 日期：2026-12-22
> 分支：`research/user-system-upgrade`（基线 `32289d3b`，合入 `main` 后删除）
> 关联：[用户系统升级研究](user-system-upgrade-research.md)、[多用户登录与 Docker 部署进展](multiuser-docker-progress.md)、[部署指南](../DEPLOY.md)

## 1. 范围

在「唯一超管 + 普通用户」两级角色与可撤销会话 Cookie 之上，把主应用从「只做门禁」升级为真多租户，并按用户决策完成认证层治理：

1. **认证层（Phase 0/1）**：旧 `.admin_password_hash` 首次登录自动迁移超管；bootstrap 先验验证码再建号；密码最小 8 位 + Argon2id（旧 PBKDF2 100k 登录时透明重哈希）；会话过期/撤销记录 7 天保留期清理；认证审计表 `auth_audit_log`；扩展端共享认证状态 5 秒 TTL 刷新；`ADMIN_AUTH_ENABLED` 注册表默认值与帮助文案对齐；删除 `src/auth.py` 重复 `verify_session`。
2. **主应用数据归属（Phase 2 方案 A）**：`analysis_history`、`alert_rules`/`alert_triggers`、`decision_signals`、`llm_usage`、`screening_runs`、`conversation_session_states` 加 `user_id`；新增按用户自选表 `watchlist_items`；历史/组合/告警/决策信号/任务/Agent 会话/用量/选股/回测/自选/个股档案接口按会话身份过滤；普通用户互相不可见，超管可跨用户，旧数据归 `''` 遗留桶（仅超管可见）。
3. **扩展应用 Docker 探索（2026-12-22）**：真实容器双镜像（主 :18130 + 扩展 :18132，共享只读认证卷）验证中发现的 14 项修复，见 §4。

明确未纳入：个人 API Token、公开注册/邀请制、第三个角色、`intelligence_sources`/`market_sentiment_snapshots`（全局资讯池/情绪快照按设计共享）、`backtest_summaries` 全局汇总（普通用户改为按本人结果动态计算）。

## 2. 架构要点

- **身份**：`api/deps.py` 新增 `read_scope_user_id`（无会话/超管 → `None` 不过滤；普通用户 → 自身 id）、`write_owner_user_id`（无会话 → `''`）、`require_owner_or_superadmin`、`has_authenticated_session`。扩展端沿用 `_read_scope_user_id` / `_owner_scope_user_id` / `_check_resource_owner`（会话为唯一来源）。
- **深层调用归属**：`src/core/owner_context.py` 的 ContextVar `owner_scope` 用于任务队列、同步分析、Agent Chat 执行等深层写入（`save_analysis_history`、`persist_llm_usage`、决策信号提取）；`TaskInfo.owner_user_id` 随任务携带，后台线程在 `owner_scope` 中执行。
- **密码策略**：`src/core/password_policy.py`（Argon2id via `argon2-cffi`，无该库时回退 PBKDF2 600k；兼容 `$argon2`、`pbkdf2_sha256$` 与旧裸 hex+盐）；`requirements.txt` 增加 `argon2-cffi>=23.1.0`。
- **只读认证卷**：`AuthService` / `CaptchaService` 在只读 `auth_accounts.db` 上初始化跳过建表/GC；`authenticate` 的 `last_login_at`/重哈希写入 best-effort；`record_audit` 写入前 `_ensure_schema`。
- **扩展端全局资源**：大盘复盘删除、`data/cache/clear`、`hyperopt/cleanup`、`cron/jobs` 认证启用时仅超管；`cron/run-log` 普通用户仅见自己的 job；超管读视图默认不过滤（与主应用一致）。

## 3. 修复清单

### 3.1 认证层

- 旧凭据迁移：`api/v1/endpoints/auth.py` 登录时先 `captcha.verify`，再在无超管且存在旧凭据时 `migrate_legacy_admin()`；`/auth/status` 与登录共用同一「是否已初始化」口径。
- 密码策略：服务层/API schema（`min_length=8`）/前端文案（`ChangePasswordCard`、`UserManagementCard`、`uiText.ts`）统一 8 位。
- 会话 GC：`SESSION_RETENTION_SECONDS = 7 * 24 * 3600`，`_purge_expired_sessions` 在 `__init__` 执行。
- 审计：`auth_audit_log` 表 + `record_audit`/`list_audit`；登录成败、登出、改密成败、用户增删改/启停/重置密码均落审计。
- 扩展端 `core/shared_auth.py`：`load_shared_auth` 按 5 秒 TTL 刷新 `refresh_auth_state()`，不再每请求重建 `AuthService`。

### 3.2 主应用多租户（Phase 2 方案 A）

- 表结构：`src/storage.py` 幂等 `ALTER TABLE ... ADD COLUMN user_id`（`_ensure_user_id_columns`）；`WatchlistItemRecord` 新表。
- 端点：`history`、`portfolio`、`alerts`、`decision_signals`、`analysis`（任务列表/流/flow/status）、`usage`、`screening`、`stocks`（自选/个股档案）、`backtest`、`agent`（chat/sessions/stream）全部按会话身份收窄；写操作校验归属，越权 403。
- 服务/仓储：`history_service`、`portfolio_service`/`portfolio_risk_service`/`portfolio_repo`、`alert_service`/`alert_worker`/`alert_repo`、`decision_signal_*`（service/outcome/reassess/extractor/repo）、`backtest_service`/`backtest_repo`、`screening_service`/`screening_funnel_service`、`task_queue`、`agent_chat_session_service`。
- 决策信号：懒回填按 owner 查历史；`holding_only` 的缓存持仓按 owner 过滤；`list_active_by_stock_actions` 按 owner。
- 个股档案：`StockProfileService.get_profile(user_id=...)` 透传 research/portfolio/monitors 三块。
- 分页：各 repo offset 统一 `min((page-1)*page_size, 2**63-1)`，超大页码返回空页而非 500。

### 3.3 扩展应用（2026-12-22 Docker 探索）

1. 只读认证卷初始化失败（`AuthService`/`CaptchaService`）→ 只读错误跳过建表/GC。
2. 旧库缺审计表时 `record_audit` 丢失 → 写入前 `_ensure_schema`。
3. 大盘复盘删除（全局共享）普通用户可删 → 认证启用时仅超管；前端 `MarketReviewView` 对非超管隐藏删除按钮；alias 透传 request。
4. `data/cache/clear`、`hyperopt/cleanup`、`cron/jobs` 无超管守卫 → 加 `_auth_enabled_for_guard` + `_require_superadmin`。
5. `cron/run-log` 普通用户读全站日志 → 仅自己的 `cron_user_jobs` / `scheduled_tasks` job。
6. 超管读视图返回超管自身 id → 默认 `None`（不过滤）；`/portfolio-p0/accounts` 超管看全部；`bulk-toggle` 会话身份 + 超管放行。
7. `backtest/compare-results` IDOR → 补归属校验（不存在 id 保持 200 + error）。
8. `/llm/chat` 的 `user_id` 可伪造、`technical/llm-insight` 用量匿名 → 会话身份。
9. 超管设置页看不到个人改密卡片 → 同时渲染 LLM 设置与 `AccountSettingsView`。
10. 主应用超大页码 500（history/alerts/portfolio/decision signals）→ offset clamp。
11. 主应用决策信号懒回填 / `holding_only` 跨用户 → owner 过滤。
12. 主应用个股档案聚合三块跨用户 → `user_id` 透传。
13. 主应用超管自选读落到全局 `STOCK_LIST` → 有会话即读自己的 `watchlist_items`。
14. 改密失败无审计 → 补失败审计。

## 4. 验收证据

### 4.1 自动化测试（本机实测，2026-12-22）

| 套件 | 结果 | 条件 |
| --- | --- | --- |
| 扩展后端全量 `python -m pytest update_version/backend/tests/ -q` | **1136 passed**, 3 skipped, 1 xfailed | 仓库根执行；新增 `test_multiuser_hardening.py` 5 项 |
| 主应用定向（auth / isolation / portfolio / backtest / history / usage / screening / alert_worker / agent_chat / api_schema / config_registry） | **410 passed** | 2026-12-22 修复后 |
| 主应用定向（decision signal / portfolio / stock profile / alert / analysis history） | **240 passed, 2 skipped** | offset clamp 与 owner 收窄后 |
| 主应用 auth + isolation 回归 | **71 passed** | 含新增超大页码回归 |
| 主应用全量（2026-12-21） | 11052 passed / 67 skipped / 8 failed | 8 个失败为本机 `.env` 的 `LITELLM_MODEL`/`ANTHROPIC_BASE_URL` 泄漏；干净 `ENV_FILE` + 去 `ANTHROPIC_BASE_URL` 下逐一通过 |
| 前端 `tsc -b` + 受影响 vitest（ChangePasswordCard / UserManagementCard / LoginPage / AuthContext） | 19 passed | — |
| 扩展前端 `vue-tsc --noEmit` + `npm run build` | 通过 | 重建 `dist/` |
| `docs/architecture/api_spec.json` | 用 `create_app().openapi()` 重新生成（minLength 6→8） | `test_api_schema_pydantic` 29 passed |

### 4.2 真实 Docker 部署（2026-12-22）

- 构建 `dsa-main:multiuser`（:18130）与 `dsa-extended:multiuser`（:18132），共享 `dsa-qa2-data` 卷：主应用读写、扩展端 `/app/data:ro`；三账号 admin/alice/bob。
- 双容器 `healthy`；`/ready` 返回 `db=ok, cron=ok`；重启后已有会话仍有效（`/api/v1/auth/status` 200）。
- 真实 HTTP 验证：主应用告警/组合/决策信号/自选/历史跨用户 403、超管跨用户可见；个股档案 monitors 只返回本人规则（alice 1 条 / bob 0 条）；超大页码返回 200。
- 扩展端真实 HTTP 验证：`cron/jobs`、`data/cache/clear`、`hyperopt/cleanup`、`market-review DELETE` 普通用户 403、超管 200；`cron/run-log` 普通用户 0 条 / 超管 10 条；`bulk-toggle` 跨用户 403；`llm/usage` 跨用户 403；`portfolio-p0` 跨用户不可见。
- agent-browser 真实 UI：登录页、账号、监控（建通知渠道）、自选（增删）、组合（建户/入金/买入）、模板（建删）、定时任务（建删）、大盘复盘（非超管无删除按钮 / 超管有）、技术分析、超管设置（LLM 设置 + 个人改密）全部渲染正常、无控制台错误。
- QA 容器、卷、网络与临时脚本已全部清理；镜像保留在本机（`dsa-main:multiuser`、`dsa-extended:multiuser`）。

## 5. 已知边界

- **未实测成功路径**：真实 SMTP / Server酱推送（缺凭据）；本轮容器未注入 LLM key，未跑真实 LLM 分析链路（单股/大盘复盘内容生成）；大盘复盘走真实 akshare 数据生成成功。
- **单实例假设**：扩展端进程内限流与缓存，未验证多副本横向扩容。
- **扩展端共享资源**：大盘复盘/全局 LLM 设置/缓存等仍为全局共享，仅写/管理操作收紧到超管；扩展端不宣称全表多租户隔离。
- **超管跨用户读**：扩展端超管读视图现在不过滤（与主应用一致），普通用户之间隔离不受影响。
- **Windows 平台限制**：`CLAUDE.md` 符号链接在 `core.symlinks=false` 下使 `scripts/check_ai_assets.py` 报错（既有平台限制，非回归）。
- **未提交/未推送的边界**：本轮改动已 commit 并合入 `main` 后推送到 `origin`；不写 `upstream`。

## 6. 回滚方式

- 单个 commit：`git revert <commit>`（或合并前 `git reset --hard 32289d3b`，需明确指示）。
- 数据迁移：`user_id` 列是幂等 `ALTER TABLE ADD COLUMN`，旧库升级后回退代码不会破坏列；`watchlist_items` 新表可保留。
- 扩展端镜像：旧镜像 `dsa-extended:multiuser` 可重新构建上一提交；QA 卷已清理。

## 7. 文件整理（2026-12-22）

| 动作 | 对象 | 原因 |
| --- | --- | --- |
| 清理 | `logs/_docker_build_*.log`、`logs/_ext_tests_20261222.txt`、`logs/_main_targeted_20261222.txt`（一次性构建/测试日志） | gitignored 的一次性产物；保留 `logs/_pytest_full_20261221.txt` |
| 清理 | 嵌套 `.omc/` 运行态（`api/v1/endpoints/.omc`、`docs/.omc`、`update_version/**/.omc` 等 10 个目录的 `state/`、`sessions/`） | OMC 工具在工作目录下自动生成的运行态，gitignored；保留根 `.omc/notepad.md`、`.omc/project-memory.json`、`update_version/frontend/.omc/project-memory.json` |
| 还原 | `.omc/project-memory.json` | 工具扫描写入的临时路径噪声，非人工维护内容 |
| 重建 | `update_version/frontend/dist/`（新 hash 资产 `index-D-NeLV7s.js` / `index-Dsu-dA2f.css`，删除旧 `index-g93pbte8.js` / `index-DYIs_uxK.css`） | 改 `App.vue`/`MarketReviewView.vue` 后必须重建 |
| 文档 | 新增 `docs/progress/project-progress-2026-12-22.md`；更新 `docs/INDEX.md`、`docs/DEPLOY.md`、`docs/DEPLOY_EN.md`、`update_version/README.md`、`docs/progress/user-system-upgrade-research.md` | 记录本轮决策、修复与验收证据；中英文部署文档同步 |
| 规则 | `AGENTS.md` §11 / §11.1 新增：只读认证卷 best-effort、超管读视图一致、全局共享资源仅超管、分页 offset clamp、聚合视图逐块收窄、扩展 dist 旧 hash 清理、嵌套 `.omc` 运行态清理 | 沉淀 2026-12-22 探索经验 |
| 未动 | 根目录 `package.json`/`package-lock.json`、`daily_stock*.bat`、根 `node_modules/`、`update_version/data/main/`（gitignored 运行时库） | 本机便利脚本/运行时数据，待用户决策或由运行时管理 |

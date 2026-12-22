# 用户系统升级研究

> 分支：`research/user-system-upgrade`（基线 `32289d3b`）
> 日期：2026-12-21
> 性质：研究 / 设计文档 + 实施记录（2026-12-21/22 已完成 Phase 0–2 方案 A 实施与扩展端 Docker 探索，见 §8/§9）
> 关联：[多用户登录与 Docker 部署进展](multiuser-docker-progress.md)、[项目进度 2026-11-20](project-progress-2026-11-20.md)、[部署指南](../DEPLOY.md)

## 0. 结论摘要

当前用户系统是「唯一超级管理员 + 普通用户」两级角色 + 可撤销不透明会话 Cookie，**认证层已经完整，但主应用只做了门禁**：所有业务数据仍是全局共享，普通用户登录后看到的和超管是同一份数据。扩展应用（`update_version`）已经按会话做了大部分数据隔离。

升级建议分两条线、按顺序做：

1. **认证层治理（小改动、高收益）**：修旧版凭据迁移死路、bootstrap 顺序、会话清理、每请求重建服务等一致性问题，补齐审计与限流。
2. **主应用数据归属（大改动、需产品决策）**：要么把扩展的归属模型搬到主应用做成真多租户，要么明确主应用是「共享工作区」并把用户管理限定在扩展端——两条路成本差一个量级，必须先决策。

## 1. 现状盘点（代码事实）

### 1.1 账号与凭据

| 项 | 现状 | 位置 |
| --- | --- | --- |
| 账号库 | SQLite `data/auth_accounts.db`（可用 `DSA_AUTH_DATA_DIR` 独立），`accounts` / `sessions` / `captcha_challenges` 三张表 | `src/services/auth_service.py:39-69` |
| 角色 | `CHECK(role IN ('superadmin','user'))`，部分唯一索引 `one_superadmin` 保证全局唯一超管 | `src/services/auth_service.py:49,58-59` |
| 密码哈希 | PBKDF2-HMAC-SHA256，100,000 轮，每账号 32 字节盐，常量时间比较 | `src/services/auth_service.py:90-92`、`src/auth.py:28` |
| 密码策略 | 仅最小 6 位（服务层）；API 层有 `max_length=256`，服务层无上限 | `src/services/auth_service.py:113-114,169-170,233-234,241-242` |
| 登录 | 用户名 + 密码 + 一次性 PNG 验证码（5 位、TTL 300s、验证即消费） | `api/v1/endpoints/auth.py:170-203`、`src/services/captcha_service.py:67-80,130-148` |
| 首次初始化 | 账号表为空时，带 `passwordConfirm` 两次一致即创建唯一超管（无公开注册） | `api/v1/endpoints/auth.py:180-189` |
| 登录限流 | 进程内字典，按 IP：5 次失败 / 300 秒窗口；`TRUST_X_FORWARDED_FOR=true` 时取 `X-Forwarded-For` 最右值 | `src/auth.py:29-30,442-493`、`api/v1/endpoints/auth.py:176-178` |
| 旧版凭据 | `.admin_password_hash` 仍可读，`migrate_legacy_admin()` 导入为 `admin` 超管 | `src/auth.py:219-240,291-297` |
| 认证开关 | `ADMIN_AUTH_ENABLED`：未显式配置时默认**开启**；仅显式 `false` 关闭 | `src/auth.py:94-131,252-258` |

### 1.2 会话

- 登录签发 `secrets.token_urlsafe(48)` 随机令牌，Cookie `dsa_session`：`HttpOnly`、`SameSite=Lax`、`Path=/`、HTTPS 或可信代理下 `Secure`，有效期 `ADMIN_SESSION_MAX_AGE_HOURS`（默认 24h）（`api/v1/endpoints/auth.py:76-88`、`src/auth.py:304-306`）。
- 服务端只存 `sha256(token)`；校验要求：未撤销、未过期、账号启用、`sessions.session_version == accounts.session_version`（`src/services/auth_service.py:279-291`）。
- 改密码 / 超管重置密码 / 禁用账号 → `session_version + 1` 并撤销该用户全部会话；删除账号外键级联删会话（`src/services/auth_service.py:197-210,252-262`）。登出只撤销当前 token。
- 会话表**没有任何清理逻辑**（无 `DELETE FROM sessions`）。

### 1.3 请求拦截与权限边界

- `AuthMiddleware` 始终注册，按 `is_auth_enabled()` 实时判断；保护范围仅 `/api/v1/*`，豁免 `login / captcha / status / health / docs / redoc / openapi.json`；通过后写 `request.state.current_user` / `request.state.user_id`（`api/middlewares/auth.py:19-70`）。
- 超管专属：`/api/v1/system/*` 整个 router 挂 `Depends(require_superadmin)`（`api/v1/router.py:75-79`、`api/deps.py:25-34`）；`/api/v1/auth/users*` 各端点逐个校验（`api/v1/endpoints/auth.py:230-305`）；`.env` 备份/恢复只允许超管（`api/v1/endpoints/system_config.py:105-130`）。
- `POST /api/v1/auth/settings` 在多用户模式下固定返回 400（`api/v1/endpoints/auth.py:289-295`）。
- 前端：`AuthContext` 调 `/auth/status`；`App.tsx` 在 `authEnabled && !loggedIn` 时跳 `/login?redirect=...`；401 拦截器整页跳登录（`apps/dsa-web/src/App.tsx:36-70`、`apps/dsa-web/src/api/index.ts:14-27`）；`SettingsPage` 对普通用户只渲染修改密码卡片（`apps/dsa-web/src/pages/SettingsPage.tsx:1508-1516`）。
- 扩展应用：`SharedAuthMiddleware` 用同一 Cookie 校验，未登录的 `/api/*` 返回 401、页面 307 跳 `/login`；`/api/v1/auth/*` 反向代理到主应用（`update_version/backend/core/shared_auth.py:225-266,146-183`）。

### 1.4 数据归属：主应用 vs 扩展应用

| 能力 | 主应用（`api/v1/endpoints/`） | 扩展应用（`update_version/backend/api/`） |
| --- | --- | --- |
| 身份来源 | 中间件写 `request.state`，但**除 auth/system_config 外没有端点消费** | 会话为唯一身份；`_read_scope_user_id` / `_owner_scope_user_id` / `_check_resource_owner`（`endpoints_v2.py:98,484,510`） |
| 历史分析 | `analysis_history` 无 `user_id` 列，按 code 批量删除不校验归属（`history.py:381-465`、`storage.py:364`） | `analysis_runs` 等四表已加 `user_id`，读写按会话收窄（`update_version/db/history.py:65,425-530`） |
| 自选股 | 全局 `STOCK_LIST` 配置，所有用户共用（`stocks.py:282-360`、`system_config_service.py:679`） | `watchlist` 表按 `user_id` 隔离（`update_version/db/history.py:533-570`） |
| 组合账户 | `owner_id` 由请求体传入，`list_accounts` 无过滤（`portfolio.py:113-145`、`schemas/portfolio.py:17`） | P0 账户按会话 owner，旧无 owner 账户仅超管可见（`endpoints_v2.py:1760-1780`） |
| 告警规则 | `AlertRuleRecord` 无 `user_id` 列（`storage.py:1041`） | `alert_rule` 等按 `user_id`（`schema.sql:51-80`） |
| 决策信号 | `DecisionSignalRecord` 无 `user_id` 列（`storage.py:1138`） | — |
| 分析任务 | `TaskInfo` 无 owner，`/tasks` 列全部任务，`/status/{task_id}` 按 id 直读（`analysis.py:735-760,1184-1210`） | v2 侧维护 `task_id → owner` 映射并校验（`endpoints_hot.py:75-103`） |
| Agent 会话 | 列表的 `user_id` 是可选 query，`{session_id}` 读/删不校验归属（`agent.py:333-390`） | — |
| LLM 用量 | `LLMUsage` 无 `user_id`，`/usage/*` 返回全局汇总（`storage.py:895`、`usage.py:73-77`） | `llm_usage` 按 `user_id` 记账（`schema.sql:221-233`） |
| 用户删除残留 | — | 跨库无法级联，提供超管显式清理接口 `POST /api/v2/admin/orphans/cleanup`（`orphan_cleanup.py`、`endpoints_v2.py:1397`） |

## 2. 发现的问题（按严重度）

| # | 级别 | 问题 | 证据 | 说明 |
| --- | --- | --- | --- | --- |
| F1 | 高 | **主应用业务接口无用户归属**：任何登录用户可看/删全部历史、全部组合、全部任务，可改全局自选（`STOCK_LIST`），`/usage` 看全局用量 | 见 §1.4；`api/v1/endpoints/*.py` 里唯一与身份相关的只有 `auth.py` 的用户管理、`portfolio.py:121,162` 把请求体的 `owner_id` 原样写入（列表/删除不过滤）、`agent.py:335` 的可选 query `user_id` | 登录门禁 ≠ 多租户。与 `multiuser-docker-progress.md`「不是全表多租户」一致，但主应用连「部分隔离」都没有 |
| F2 | 高 | **旧版 `.admin_password_hash` 安装升级后无法登录，且可被新密码接管**：`/auth/status` 用 `list_users() or has_stored_password()` 判 `passwordSet=true`，前端不显示确认密码框；`/auth/login` 只用 `list_users()` 判初始化，于是走 bootstrap 分支，无 confirm 返回 400 `password_mismatch`；带 confirm 提交任意新密码则直接创建超管，旧密码失效 | `api/v1/endpoints/auth.py:153` vs `:180-189`；`src/auth.py:291-297` 的 `migrate_legacy_admin()` 在登录路径从未被调用 | 已用脚本复现：旧凭据 + 无 confirm → 400；旧凭据 + confirm + 新密码 → 200 且旧密码失效 |
| F3 | 中 | **首次 bootstrap 在验证码校验之前执行**：空库时先 `ensure_superadmin` 再验 captcha，验证码错误虽返回 400，但超管账号已按请求密码落库 | `api/v1/endpoints/auth.py:180-194` | 已复现：错误验证码 → 400，但 `list_users()` 已有 `admin`。验证码对「创建超管」这一步不生效，存在抢注窗口 |
| F4 | 中 | **会话表只增不删**：过期/撤销会话永久保留，无 GC | `src/services/auth_service.py` 全文无 `DELETE FROM sessions` | 长期运行会话表膨胀；也影响「活跃会话」类功能 |
| F5 | 中 | **扩展端每请求重建 AuthService**：`load_shared_auth()` 每次请求 `refresh_auth_state()` → 置空 `_auth_service` → `get_auth_service()` 新建实例并 `executescript` 建表语句；同时重新读 `.env` | `update_version/backend/core/shared_auth.py:63-70,234`、`src/auth.py:242-250,268-277` | 正确性不受影响，但每请求多一次 SQLite 连接 + 文件读；主应用 `_allow_env_backup_access` 也每请求 `refresh_auth_state()`（`system_config.py:113`） |
| F6 | 中 | **密码哈希与策略偏弱**：PBKDF2 100k 低于当前常见基线（OWASP 600k）；最小 6 位、无上限（服务层）、无复杂度 | `src/services/auth_service.py:92,113`、`src/auth.py:28,349-355` | 升级需兼容旧哈希：登录时校验通过后透明重算 |
| F7 | 中 | **登录防护仅按 IP 且为进程内状态**：多 worker/多副本各自计数；无按账号锁定；`/auth/captcha` 无限流（仅靠签发时清理过期 1h 记录） | `src/auth.py:459-493`、`api/v1/endpoints/auth.py:141-146` | 同 NAT 多用户会共享配额；攻击者可换 IP 或刷验证码表 |
| F8 | 中 | **主应用无认证/账号审计**：登录成败、用户增删改、密码重置均无留痕（仅扩展有 `audit_log`） | 主应用无 audit 模块；扩展 `update_version/backend/core/audit.py` | 排障与追责都缺证据 |
| F9 | 低 | **角色被 `CHECK` 约束写死为两种**，SQLite 不能 `ALTER` CHECK，加角色（如 `admin`/`viewer`）需重建 `accounts` 表 | `src/services/auth_service.py:49` | 影响 Phase 3 的实现方式 |
| F10 | 低 | **遗留死代码与重复定义**：`src/auth.py` 有两个 `verify_session`（后者覆盖前者）；`_session_secret` / `rotate_session_secret` / `_load_session_secret` / `_get_session_secret` / `create_session()` 属于已废弃的签名令牌时代，仅测试引用；`change_role` 无生产调用 | `src/auth.py:134-187,314,342-346,426-434,437-439`；`src/services/auth_service.py:212-219` | 清理时需同步 `tests/test_auth.py` 里引用这些函数的用例 |
| F11 | 低 | **配置元数据/文案与运行时不一致**：`ADMIN_AUTH_ENABLED` 在注册表 `default_value` 为 `false`，运行时未配置时默认开启；前端帮助文案仍写「请通过 WebUI 的认证设置入口启用或关闭」，但该入口已下线（`/auth/settings` 固定 400） | `src/core/config_registry.py:3678`、`src/auth.py:126-131`、`apps/dsa-web/src/locales/settingsHelp.ts:810` | 运维读文档会得出错误结论 |
| F12 | 低 | **主应用无「会话管理」与 Bearer/API Token**：不能查看/踢出其他会话；文档明确 API 仅支持 Cookie，非浏览器客户端只能走登录接口或关闭认证 | `docs/DEPLOY.md:69` | 影响自动化接入与多设备场景 |

## 3. 升级目标

### 3.1 必须（正确性与安全）

- 修 F2、F3：旧凭据能正常迁移登录；bootstrap 与验证码顺序正确。
- 修 F1 中的写/删路径：至少让「删除/修改他人数据」和「改全局配置」受超管约束；读路径是否隔离取决于 §8 决策。
- 修 F4、F5：会话清理；避免每请求重建服务。
- 补 F8：认证与账号管理审计（落主应用库，扩展可复用同一张表或各记各的）。

### 3.2 应该（可运维）

- F6：密码哈希升级（scrypt 或 PBKDF2 600k，带版本前缀，登录时透明重哈希）；统一密码长度上限。
- F7：按 IP + 账号双维度限流；captcha 端点限流；限流状态说明（单进程或外部存储）。
- F11：配置注册表默认值与帮助文案对齐。
- F12：会话列表/撤销其他会话（先做「撤销全部」即可，改动小）。

### 3.3 可选（产品能力）

- 角色扩展（`admin` 只读/运营、`viewer`），需要先做 F9 的表重建迁移。
- 个人 API Token（`Authorization: Bearer`），带 scope 与过期时间。
- 自助改密之外的账户生命周期：邀请链接、强制首次改密、密码过期策略。
- 2FA / SSO：当前代码无任何基础，属于新增模块，不建议在本次升级内做。

## 4. 分阶段路线

### Phase 0 — 认证一致性修复（小 diff，建议先做）

1. **旧凭据迁移**：`auth_login` 在 `list_users()` 为空但 `has_stored_password()` 为真时，先 `migrate_legacy_admin()` 再走正常认证；`/auth/status` 与登录用同一个「是否已初始化」判定函数，避免两处口径不一致。回归：旧凭据文件 + 正确旧密码（无 confirm）→ 200；旧凭据 + 错误密码 → 401，且不创建新超管。
2. **bootstrap 顺序**：先验证 captcha 再 `ensure_superadmin`；或把 bootstrap 独立成「设置管理员」步骤（前端 `setupState=setup_required` 已有入口）。回归：错误验证码不产生账号。
3. **死代码清理**：删除重复 `verify_session`、废弃的 `.session_secret` 系列（保留读取兼容或直接移除）并同步 `tests/test_auth.py`。
4. **配置对齐**：`config_registry` 的 `default_value`、`settingsHelp` 文案改为「认证始终开启，不可在网页关闭」。
5. **审计**：在 `auth_login` / `auth_logout` / `auth_change_password` / 用户管理端点上记录 `actor / action / target / ip / 结果`；主应用建 `auth_audit_log` 表（SQLite 自动建表 + 定期清理即可）。

### Phase 1 — 会话与凭据治理

1. **会话 GC**：`create_session` 或应用 lifespan 定时任务里删除 `expires_at < now - 7d` 或已撤销超过 7d 的行（与 `captcha_challenges` 的清理方式一致）。
2. **扩展端服务复用**：`SharedAuthMiddleware` 不再每请求 `refresh_auth_state()`；改为按文件 mtime 或 TTL（如 5s）刷新 `_auth_enabled`，`_auth_service` 保持单例。`refresh_auth_state()` 只由显式配置变更调用。
3. **哈希升级**：`password_hash` 存 `pbkdf2_sha256$<iter>$<salt>$<hash>` 或 `scrypt$...` 前缀；`authenticate` 校验通过且算法过旧时写回新哈希。
4. **限流增强**：登录失败计数增加按用户名的维度（防分布式撞库）；`/auth/captcha` 加按 IP 限流；限流实现保持进程内即可，文档写明单实例假设（与 `update_version/README.md` 的「并发写场景不横向扩容」一致）。
5. **会话可见**：`sessions` 表增加 `user_agent` / `created_ip`（可选），提供 `GET /auth/sessions` 与 `POST /auth/sessions/revoke-others`。

### Phase 2 — 主应用数据归属（二选一，需决策）

**方案 A：真多租户（工作量大，约等于把扩展的隔离模式搬一遍）**

- 给主应用私有表加 `user_id`（`TEXT NOT NULL DEFAULT ''`），旧数据进 `''` 遗留桶（与 `update_version/db/history.py:122-143` 同一约定）：
  - `analysis_history`（含回测结果关联表可经 `analysis_history_id` 间接归属）
  - `alert_rules` / `alert_triggers`
  - `decision_signals` 及 outcome/feedback 表
  - `llm_usage`
  - `screening_runs`
  - `portfolio_accounts` 已有 `owner_id`，只需在端点层用会话填充并过滤（目前靠请求体）
- 端点层统一引入类似 `api/deps.py:require_superadmin` 的 `current_user_id` 依赖；写接口默认 `owner = session.id`，超管可跨用户；读列表默认按 owner 过滤；按 id 直读/删除先校验归属。
- 分析任务：`TaskInfo` 增加 `owner_id`，`/analysis/tasks`、`/status/{id}`、`/tasks/stream`、`/tasks/{id}/flow` 按会话收窄。
- Agent 会话：`conversation_messages.session_id` 与用户绑定，`/agent/chat/sessions*` 从会话身份推导，不再信任 query `user_id`。
- 自选股：`STOCK_LIST` 是全局 `.env` 配置，主应用自选改为按用户表，或明确「自选是管理员维护的全局列表」。
- 每个表都要写迁移 + 旧数据 `''` 桶回归测试；`/api/v1/system/*` 已超管专属，不需要动。

**方案 B：保持单租户共享工作区（小改动，明确语义）**

- 承认主应用是「一个团队共用一个工作区」，只把「会破坏全局状态」的操作收紧到超管：
  - `DELETE /history*`、`DELETE /portfolio/accounts*`、`DELETE /portfolio/trades*`、`DELETE /alerts/rules*`、`POST /stocks/watchlist/*`（改的是全局 `STOCK_LIST`）→ 仅超管或显式 `owner` 校验。
  - `/usage/*` 看全局用量可接受；或按 `call_type` 聚合对普通用户隐藏费用字段。
- 文档（`DEPLOY.md`、`README`）明确「多用户隔离只在扩展应用内完整生效」。
- 代价：普通用户仍共享数据，不能宣称多租户。

**建议**：如果产品定位是「个人/小团队自部署」，选 B 并把扩展作为多用户能力主入口；如果要把主应用当 SaaS 卖，选 A。两者都要先做 Phase 0/1。

### Phase 3 — 角色模型扩展（按需）

- 现状 `CHECK(role IN ('superadmin','user'))` 不能 `ALTER`：SQLite 需「建新表 → 拷贝 → 删旧表 → 改名」重建，与 `update_version/db/history.py:68-120` 重建 `analysis_templates` 的做法相同。
- 更彻底的做法是新增 `roles` / `role_permissions` 表，`accounts.role` 去掉 CHECK，权限判断集中到一个 `has_permission(principal, action)` 函数；但当前只有两个角色，建议等出现第三个角色再动。
- 新增角色时同步：前端 `AuthRole` 类型、`AccountMenu` 角色文案、`SettingsPage` / `UserManagementCard` 的 `role === 'superadmin'` 判断（目前散落在 4 处）。

### Phase 4 — 接入能力（可选）

- 个人 API Token：`api_tokens(id, user_id, token_hash, name, scopes, expires_at, revoked_at, last_used_at)`；`AuthMiddleware` 同时接受 `Authorization: Bearer`；写操作只允许带对应 scope。
- 自助注册 / 邀请链接：需要产品先决定是否开放注册（当前 `registrationEnabled: false` 是硬编码在 `/auth/status` 响应里，`api/v1/endpoints/auth.py:166`）。

## 5. 数据模型与迁移要点

| 变更 | 方式 | 注意 |
| --- | --- | --- |
| 业务表加 `user_id` | `ALTER TABLE ... ADD COLUMN user_id TEXT NOT NULL DEFAULT ''`（幂等） | 旧数据归 `''` 遗留桶；查询用 `is not None` 而不是真值判断（扩展已踩过 `if user_id:` 的坑） |
| `accounts.role` 加角色 | 重建表（SQLite 不能改 CHECK） | 必须保留 `one_superadmin` 部分唯一索引；迁移前备份 `auth_accounts.db` |
| 密码哈希格式升级 | 在 `password_hash` 内加算法前缀，兼容旧裸 hex | 登录时透明重哈希；`import_superadmin` 迁移旧凭据时也走同一校验函数 |
| 会话表加列 / GC | `ALTER TABLE sessions ADD COLUMN ...`；删除语句定期执行 | 会话表由 `AuthService.__init__` 建表，需同步在 `__init__` 里做幂等补列 |
| 主应用审计表 | 新表 `auth_audit_log` | 与扩展 `audit_log` 分开或统一命名，避免两库同名不同结构 |

## 6. 兼容性矩阵

| 场景 | 约束 |
| --- | --- |
| `ADMIN_AUTH_ENABLED=false` 本地/纯 API 模式 | 所有 `_read_scope_user_id` 类逻辑要保持「无会话回退旧行为」；主应用改归属时不能破坏无认证模式 |
| 桌面端（`DSA_DESKTOP_MODE` + `dsa_desktop_session` Cookie） | `.env` 备份入口有单独桌面分支（`api/v1/endpoints/system_config.py:105-145`），认证改动不能误伤 |
| 扩展应用共享认证 | `DSA_AUTH_DATA_DIR` 只读挂载、`/api/v1/auth/*` 代理；改 `AuthService` schema 时扩展进程也要能打开新库（幂等建表/补列必须在只读场景下不写库或由主应用先完成迁移） |
| `X-User-Id` 旧兼容 | 扩展在认证关闭时才认该头；主应用不要引入对该头的信任 |
| 上游合并 | `api/v1/endpoints/auth.py`、`src/auth.py` 每次合并上游都会冲突（见 `project-progress-2026-12-21.md` 冲突表），改动尽量小、集中 |

## 7. 验证计划

- 单元/接口测试（主项目 `tests/`）：
  - 旧凭据迁移：文件存在 + 正确旧密码无 confirm → 200；错误密码 → 401 且不建号。
  - bootstrap：错误验证码不建号；正确验证码 + 两次一致密码 → 建超管并登录。
  - 会话 GC：过期/撤销会话被清理，未过期保留。
  - 哈希重算：旧 PBKDF2 哈希登录成功后落库为新格式。
  - 审计：登录成功/失败、改密、用户增删改各产生一条记录。
  - Phase 2 方案 A 时：每个表「A 读不到 B 的、超管能跨用户、旧数据只在 `''` 桶可见」三件套。
- 回归范围：`tests/test_auth*.py`、`tests/test_captcha_service.py`、`tests/test_api_security_guard.py`、`tests/test_auth_authorization.py`、`tests/test_web_auth_smoke_isolation.py`；扩展 `update_version/backend/tests/test_auth_required.py`、`test_multiuser_*.py`。
- 文档契约：改 `docs/architecture/api_spec.json` 需用 `create_app().openapi()` 重新生成并跑 `tests/test_api_schema_pydantic.py`。

## 8. 已决策（2026-12-21）与实施状态

1. **主应用数据归属：选 A（真多租户）**。已实施：`analysis_history`、`alert_rules`/`alert_triggers`、`decision_signals`、`llm_usage`、`screening_runs`、`conversation_session_states` 加 `user_id`；新增 `watchlist_items` 按用户自选表；历史/组合/告警/决策信号/任务/Agent 会话/用量/选股/回测/自选接口按会话过滤，普通用户互相不可见、超管可跨用户、旧数据归 `''` 遗留桶（仅超管可见）。
2. **角色**：维持「超管 / 普通用户」两种。
3. **个人 API Token**：不需要。
4. **密码策略**：最小 8 位；Argon2id（`argon2-cffi`，argon2-cffi 默认参数），旧 PBKDF2 100k 哈希仍可校验并在登录时透明重哈希；服务层/API 层/前端文案统一为 8 位。
5. **建号方式**：继续只由超管建号，不开放公开注册。

已完成的认证层修复：旧 `.admin_password_hash` 首次登录自动迁移超管（保留旧密码）；bootstrap 先验验证码再建号；会话过期/撤销记录 7 天后清理；扩展端共享认证状态 5 秒 TTL 刷新；`src/auth.py` 删除重复 `verify_session`；`ADMIN_AUTH_ENABLED` 注册表默认值与帮助文案对齐。

回归：`tests/test_multiuser_data_isolation.py`（8 项）、`tests/test_auth_service.py` 新增 4 项、auth + isolation 全量 70 项通过。另补认证审计表 `auth_audit_log`（登录成败/登出/改密/用户增删改/重置密码）。

全量后端测试（2026-12-21，`python -m pytest tests/`，排除 3 个平台/打包脚本）：11052 passed / 67 skipped / 8 failed。8 个失败全部是本机 `.env` 的 `LITELLM_MODEL`/`ANTHROPIC_BASE_URL` 环境变量泄漏进测试所致（`test_ai_review_github_api`、`test_efinance_main_indices`、`test_generation_params_temperature`、`test_llm_cloud_native`、`test_llm_native_resolver` ×3、`test_screening_config_env`），在干净 `ENV_FILE` + 去掉 `ANTHROPIC_BASE_URL` 下逐一复跑全部通过；与本次改动无关。

未纳入本次隔离的范围（明确边界）：`intelligence_sources`/`intelligence_items`、`market_sentiment_snapshots` 是全局资讯池/市场情绪快照（按设计全用户共享）；`backtest_summaries` 仍为全局汇总，普通用户的回测汇总改为按本人结果动态计算；`STOCK_LIST` 全局配置仍由 `.env` 维护，普通用户的自选改走 `watchlist_items` 表，未登录/本地模式仍读写 `STOCK_LIST`。


## 9. 2026-12-22 扩展应用 Docker 探索与修复

探索方式：用本机 Docker Desktop 构建 `dsa-main:multiuser`（:18130）与 `dsa-extended:multiuser`（:18132）两个容器，共享 `dsa-qa2-data` 卷（主应用读写、扩展端 `/app/data:ro` 只读），用 admin/alice/bob 三个账号（独立 QA 卷）验证真实 HTTP + agent-browser UI 流程；QA 容器与卷在结束后删除。

本轮发现并修复：

1. **只读认证卷初始化失败**：`AuthService.__init__` 无条件执行 `CREATE TABLE ... auth_audit_log` + 会话 GC `DELETE`，在扩展端只读挂载的 `/app/data/auth_accounts.db` 上抛 `attempt to write a readonly database` → 扩展端所有认证检查 500。修复：`_init_schema` 捕获只读错误跳过建表/GC；`authenticate` 的 `last_login_at`/重哈希写入同样 best-effort 跳过；`CaptchaService.__init__` 同理。
2. **旧库缺审计表时审计写入丢失**：`record_audit` 先 `_ensure_schema` 再插入，老库首次登录的审计不再静默失败。
3. **扩展端大盘复盘删除是全局共享资源**：普通用户（bob）可 `DELETE /api/v2/market-review/{date}` 删掉全站共享复盘。修复：认证启用时删除仅超管（本地模式保持旧行为），前端 `MarketReviewView` 对非超管隐藏删除按钮；`/hot-analysis/market-review/{date}` alias 同样透传 request。
4. **扩展端全局管理端点无超管守卫**：`POST /api/v2/data/cache/clear`、`POST /api/v2/backtest/hyperopt/cleanup`、`GET /api/v2/cron/jobs` 普通用户可调用；已加认证启用时的超管守卫（`_auth_enabled_for_guard`）。
5. **扩展端 cron run-log 跨用户可读**：`GET /api/v2/cron/run-log` 返回全站执行日志；普通用户现在只看自己 `cron_user_jobs` / `scheduled_tasks` 对应的 job 日志，超管看全部。
6. **扩展端超管读视图不一致**：`_read_scope_user_id` 对超管未声明 `user_id` 时返回超管自身 id（只看到自己的数据），与主应用「超管看全部」不一致；改为返回 `None`（不过滤）；`/portfolio-p0/accounts` 超管直接返回全部账户（含无 owner 遗留账户）；`bulk_toggle` 用会话身份 + 超管放行。
7. **扩展端 `backtest/compare-results` IDOR**：任意登录用户可对比他人的回测结果；已补归属校验（不存在的 id 保持旧 200 + error 载荷）。
8. **扩展端 LLM 用量归属**：`/llm/chat` 的 `user_id` 可被 payload 伪造记到他人名下；改用会话身份；`/technical/llm-insight` 也把用量归到会话用户。
9. **扩展端超管改密入口缺失**：设置页对超管只渲染 LLM 设置，`AccountSettingsView` 被隐藏，超管无法在扩展 UI 改自己的密码；改为超管同时看到 LLM 设置与个人账号卡片。
10. **主应用超大页码 500**：`page=999999999999999999999` 让 `(page-1)*page_size` 溢出 SQLite 64 位整数 → `OverflowError` 500（history / alerts rules+triggers / portfolio trades+cash+corporate / decision signals+outcomes）；各 repo 的 offset 统一 clamp 到 `2**63-1`。
11. **主应用决策信号懒回填越权**：`_backfill_analysis_signal_from_history` 按 id 直读 `analysis_history` 未按 owner 收窄，可能为他人的历史生成信号；已按 `user_id` 过滤。`holding_only` 的缓存持仓查询补 `owner_id` 过滤（普通用户只按自己的持仓过滤）。
12. **主应用个股档案聚合跨用户泄露**：`StockProfileService` 的 research（历史报告）、portfolio（是否持有）、monitors（告警规则）三块未按会话 owner 过滤；`get_profile` 增加 `user_id`，端点传 `read_scope_user_id`（无会话/超管不传，保持契约）。
13. **主应用超管自选读**：超管读 `/api/v1/stocks/watchlist` 之前落到全局 `STOCK_LIST`，改为有会话就读自己的 `watchlist_items`；新增 `has_authenticated_session` 助手。
14. **登录/改密审计补齐**：`change_password` 失败也记录审计；`auth_audit_log` 在旧库首次审计写入时自动建表。

验证：扩展后端全量 1136 passed / 3 skipped / 1 xfailed；主应用定向 410 passed；新增 `update_version/backend/tests/test_multiuser_hardening.py`（5 项）与 `tests/test_multiuser_data_isolation.py` 新增超大页码回归；两个镜像重建后容器 healthy，真实 HTTP 隔离/越权用例与 agent-browser UI 全页签（登录、账号、监控、自选、组合、模板、定时、大盘复盘、技术分析、超管设置）通过。

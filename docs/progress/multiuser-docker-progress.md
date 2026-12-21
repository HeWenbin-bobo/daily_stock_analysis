# 多用户登录与 Docker 部署：进展与验收记录

> 分支：`feature/docker-deploy-user-login`（基线 `6326e4c6`，尚未 commit / push）
> 最近更新：2026-11-13
> 关联文档：[CHANGELOG](../CHANGELOG.md)、[扩展应用 README](../update_version/README.md)、[部署指南](../DEPLOY.md)

本文件记录这次「Docker 部署 + 多用户登录」改造的实际范围、验收证据和**已知边界**。它回答三个问题：改了什么、怎么证明它work、哪些还没验证。

## 1. 目标与范围

| 目标 | 状态 |
| --- | --- |
| 主应用与扩展应用（`update_version`）共享同一套登录 | 已完成 |
| 唯一超级管理员，普通用户由管理员创建，无公开注册 | 已完成 |
| 登录与创建用户均需一次性人机校验（CAPTCHA） | 已完成 |
| 登录先于进入应用：未认证页面跳登录、API 返回 401 | 已完成 |
| 本机 Docker Desktop 实际部署主应用 + 扩展应用 | 已完成 |
| 扩展应用业务页签真实可用（非只读、非 mock） | 已完成，见 §4 |

不在本次范围：全部业务表的逐表多租户隔离、PostgreSQL 迁移、外部通知渠道的凭据交付。

## 2. 架构要点

- **身份唯一来源**：`SharedAuthMiddleware` 用可撤销会话解析 `request.state.current_user`，`request.state.user_id` 派生自它。`X-User-Id` 在启用认证后**不是**身份来源。
- **扩展复用主应用账户库**：`DSA_AUTH_DATA_DIR` 指向只读共享目录；扩展的业务库通过 `V4_MAIN_DATABASE_PATH` 与认证目录分离，否则组合接口会写只读卷失败。
- **写操作受控**：`_owner_scope_user_id()` / `_check_resource_owner()` 在会话存在时以会话为准；显式声明他人 `user_id` 返回 403，超管可跨用户。
- **读操作受控**：`_read_scope_user_id()` 让列表默认只返回本人，`{id}` 直读要校验归属。
- **部署形态**：主应用 `8000`、扩展 `8002`；扩展通过 `DSA_AUTH_SERVICE_URL` 反向代理 `/api/v1/auth/*`，Cookie 同源。

部署变量与挂载说明见 [update_version/README.md](../../update_version/README.md)、[DEPLOY.md](../DEPLOY.md)。

## 3. 本次修复清单（按语义归类）

### 3.1 认证与权限

- 会话失效/用户被删后，扩展工作台收到 401 跳回登录页（入口级 `authExpiryGuard` 拦截 fetch 与 XHR）。
- 全局模型配置与连接测试仅超管可用；无身份默认拒绝，关闭普通认证也不能用自填 header 绕过。
- 用户停用/重置密码/删除按真实 ID 与方法转发（修复 `{path}` 字面量导致「删除 204 但仍能登录」）。

### 3.2 数据归属

- 读接口按会话限定：策略、回测结果、参数优化、模拟盘、组合、异动、通知。
- 写接口按会话限定：通知渠道、异动规则、模拟盘账户与下单、组合持仓与交易、资金流水、社区分享。
- P0 组合账户创建写入会话 owner；升级前无 owner 的旧账户只对超管可见。

### 3.3 业务正确性

- 策略 DSL 支持「收盘价 vs 均线」「均线 vs 均线」比较与交叉；此前 LLM 把「20 日均线」误编译成「价格 > 20 元」。
- Hyperopt 优化比较周期而非把均线周期当阈值；返回并展示 `n_trials` / `early_stopped`。
- 组合页新增「入金/出金」；持仓表格按 `accounts[i].positions` 展平渲染（此前从不显示）；负现金给出提示。
- 资金流水与交易补上限护栏（金额/数量 ≤1e12、价格/费用 ≤1e9），与主项目 P0 schema 对齐。

### 3.4 部署与界面

- 扩展 Docker 镜像分离只读认证卷与可写业务卷；`DSA_WRITABLE_DIRS` 覆盖 entrypoint 默认值。
- 小视口侧边栏可滚动，设置入口不再被裁切。
- 主应用与扩展均有常驻账号菜单（身份、设置、修改密码、退出）。

## 4. 验收证据

### 4.1 自动化测试（本机实测）

| 套件 | 结果 |
| --- | --- |
| 主后端 `pytest -m "not network"` | 8507 passed / 27 skipped |
| 扩展后端 `pytest update_version/backend/tests` | 888 passed / 2 skipped / 1 xfailed |
| 主前端 `vitest run`（单工作进程） | 1381 passed / 2 skipped（109 文件） |
| 主前端 lint + build + build:auth | 通过 |
| 扩展前端 `vue-tsc` + `vite build` | 通过 |
| `scripts/ci_gate.sh syntax` / `flake8` 阻断项 | 通过 |

> 主前端并行跑时曾出现 4 项 5s 超时，单工作进程全量通过，判定为资源竞争而非逻辑失败。

### 4.2 真实 Docker 部署

- 主应用 `http://127.0.0.1:18030`、扩展 `http://127.0.0.1:18032`，均 `healthy`。
- 另按 README 的 compose 路径独立部署一份（`dsa-compose-qa`，`:18052`）验证文档可用。
- 容器重启后业务库表结构、ETF 报告仍在，登录门禁恢复（根路径 307 → `/login`）。

### 4.3 真实外部服务

| 链路 | 证据 |
| --- | --- |
| MiniMax LLM | 返回真实内容，`mocked=false` |
| 行情 | baostock 真实报价，`isMock=false` |
| 企业微信 webhook | POST 到达外部接收端，日志 `success` |
| Server酱 | 无效 key → 400 + 重试 2 次 + 日志 `failed` |
| 邮件 | 内网 SMTP 被 SSRF 拦截；外网不可达 → 重试 + `failed` |
| ETF 轮动 | 真实数据生成报告并落盘 `reports/etf_rotation_*.md` |
| 单股 / 深度研究 / 回测 / Hyperopt | 真实模型与真实 K 线跑通 |

### 4.4 真实 UI 流程

- 16 个页签逐一打开，均渲染自身内容，无控制台错误。
- 组合页：建户 → 入金 → 买入 → 现金与持仓数值正确。
- 普通用户登录后只见「账号」入口；删除账号后下一次业务请求跳登录页。
- 匿名新浏览器访问主页面强制进入登录。

## 5. 已知边界（不要当成已完成）

- **不是全表多租户**：历史报告、自选、模板、定时任务等仍沿用原有 `user_id` 语义。
- **未实测成功路径**：真实 SMTP 投递、真实 Server酱 key 推送（缺凭据）；只验证了失败与重试。
- **P0 组合允许负现金**：这是上游服务层语义（支持补录/融资），扩展用提示而非拒绝。
- **上游数据源抖动**：akshare/efinance 偶发断连走 fallback，ETF 报告的复权/数据源告警属真实数据现象。
- **单实例假设**：扩展用进程内缓存与单例，未验证多副本横向扩容。

## 6. 回滚方式

1. 代码未提交，`git checkout -- .` 即可丢弃工作区改动（先确认无未保存成果）。
2. 容器：删除 `dsa-fullqa-extended` / `dsa-compose-qa` 并按旧镜像重启；数据在独立卷中，不随容器删除。
3. 认证：账户库 `data/auth_accounts.db` 独立存放，回滚应用不会破坏已建账号。

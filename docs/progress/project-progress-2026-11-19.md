# 项目进度：扩展应用安全加固与隔离收尾（2026-11-19）

> 第 17-20 轮探索模式交付。前序轮次（6-16）见 `exploration-round6-delivery.md`。
> 本文是阶段性进度文档（AGENTS.md §11.1）：范围、架构要点、修复清单、验收证据、已知边界、回滚方式。

## 范围

对 `update_version` 扩展应用做多用户隔离收尾 + SSRF/输入护栏/资源清理加固。
主线：**用户隔离改造此前只改了读侧，本轮系统清扫写/删/触发/任务/审计的同族缺口**。

## 架构要点

- **会话是唯一身份来源**：`SharedAuthMiddleware` 把可撤销会话解析成
  `request.state.current_user` / `request.state.user_id`（认证模式下 = `principal.id`）。
  `X-User-Id`、payload `user_id`、前端存的 `userId` 都只是「申请人」，不作身份。
- **三层归属辅助**：写接口 `_owner_scope_user_id`、读接口 `_read_scope_user_id`、
  资源比对 `_check_resource_owner`；endpoints_hot 用 `_request_owner` / `_owner_scope_or_none`。
- **`''` 遗留桶**：迁移来的旧数据归 `user_id=''`（本地模式 `ADMIN_AUTH_ENABLED=false`
  的归属），语义是「旧版所有人共用一份」——新用户看不到，也不被错算给真实用户。
- **超管跨用户**：`role == "superadmin"` 可读/写他人，普通用户显式声明他人身份 → 403。

## 修复清单（14 项）

### 用户隔离收尾（8）
1. 分析历史写入丢归属（`save_analysis_run` 不传 user_id → 落共享 `''` 桶）
2. `POST /hot-analysis/compare` 越权读他人完整分析
3. `DELETE /hot-analysis/history/{id}` 越权删
4. `POST /scheduled-tasks/{id}/run` 越权触发他人任务（烧 LLM 额度）
5. `DELETE /scheduled-tasks/{id}` 越权删
6. `POST /cron/trigger/{job_id}` 越权触发
7. 转账归属 fail-open（`server_uid or payload.user_id` + `if effective_uid:` 跳过，
   知道 account_id 即可搬空他人账户）
8. rebalance + llm/usage + 分析任务 status/cancel/stream 越权读
   （持仓 / LLM 费用 / LLM 私有分析结果）

### SSRF 三层缺口（2）
9. `_is_private_ip` 漏 CGNAT `100.64.0.0/10`（云内网）→ webhook/SMTP 可打该段
10. LLM `base_url` `_reject_ssrf_host` 只查 IP 字面量 → 域名解析绕过
    （`169.254.169.254.nip.io`）+ 内网字面量放行。**精修放行 RFC1918/回环/ULA**——
    cc-switch 本地代理（`127.0.0.1:15721`）是合法功能，一刀切会打断部署。

### 输入护栏（2）
11. place_order / hyperopt `epochs` 非数值输入（list/dict/NaN/inf）→ 500，改 400
12. LLM 端点（`/backtest/strategies/{id}/compile`、`/settings/llm/test`）无限流，
    本人账号（或被盗超管会话）可无限刷 token 费用 → 分别限 5/min、10/min

### 资源/审计（2）
13. 应用关闭不清理后台落库 watcher（`_BACKGROUND_TASKS`）→ 结果不落库，
    lifespan shutdown 统一 cancel
14. deep-research 审计用可伪造 `payload.user_id` → 张冠李戴，改 `_actor_of` 会话优先

### 一致性（非缺陷，行为等价）
- 6 文件 list 函数 `if user_id:` → `is not None`（消 falsy 反模式，`''` 桶语义统一）

## 验收证据（样本与条件）

- **全量后端**：1131 passed / 3 skipped / 1 xfailed / 0 failed（435s，
  `pytest update_version/backend/tests`，Python 3.12.13，本机 miniforge env）。
  从第 16 轮的 1057 增至 1131（+74 通过，新增 17 个回归测试文件）。
- **容器/宿主一致性**：11 个改动文件 md5 全 `DIFF=0`（镜像 `dsa-extended:multiuser`，
  容器 `dsa-fullqa-extended` 端口 18032）。
- **容器内真实跨用户 E2E**（DB 签 superadmin + alice 会话 token，绕 CAPTCHA）：
  alice 查 admin 的 `/portfolio/rebalance`、`/llm/usage` → **403**；本人 → 200；
  superadmin 跨 → 200。测试账号停用（is_active=0）、会话删除、测试数据清理。
- **SSRF 实测 21 项**：云元数据/CGNAT/AWS-IPv6/组播/混合解析拒；
  公网 OpenAI/DeepSeek + RFC1918/localhost/host.docker.internal 放行。
- **优雅停机**：SIGTERM 日志含 `update_version stopped` + `Application shutdown complete`。
- **UI 冒烟**（Playwright + DB 签会话注入 cookie）：18 页签全渲染、监控中心完整、
  新建规则表单缺类型时前端校验拒绝提交、控制台 0 错误。

## 已知边界

- **登录 UI 全流程（CAPTCHA PNG）未用真实浏览器点通**：视觉模型按安全策略拒解验证码。
  已用「DB 直接签会话 token + cookie 注入」替代验证中间件链路与跨用户隔离——
  这是「做了但没用最终用户路径验证成功路径」，登录表单本身的真实渲染未覆盖。
- **`''` 遗留桶默认共享读**：迁移来的旧数据按「旧版共用」语义，本地模式（无认证）下
  所有请求共享。如需清理已删账号的遗留数据，走 `POST /admin/orphans/cleanup`（超管）。
- **未提交**：所有改动在工作区（20 后端文件 + 13 新测试文件），未 commit/push。

## 回滚方式

- 单项修复均为独立小 diff，可 `git diff <file>` 定位后逐文件 `git checkout -- <file>` 回退。
- 部署到容器的改动经 `docker cp` 覆盖，回滚镜像内文件同样用 `docker cp` + `docker restart`；
  全量回退则重建镜像（`MSYS_NO_PATHCONV=1 BUILDKIT_SYNTAX=docker/dockerfile:1.7 docker build
  -f update_version/Dockerfile -t dsa-extended:multiuser .`）。
- 数据库 schema 变更（watchlist/analysis_templates 重建）已在前序轮次完成并稳定运行，
  本轮无 schema 变更，回滚代码不影响数据。

## 记忆（已持久化）

- `dsa-ratelimit-fake-request-stub`：给端点加限流会让 `SimpleNamespace` 假 request
  测试崩（无 `.client`），修测试打桩限流、不削生产护栏。
- `dsa-ssrf-granularity-local-llm-proxy`：SSRF 防护粒度分场景——webhook 封全部私网，
  LLM base_url 必须放行 RFC1918/回环/ULA（本地代理合法），只拦云元数据/CGNAT/保留段。

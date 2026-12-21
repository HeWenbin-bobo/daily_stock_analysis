# 探索模式续作 checkpoint（2026-11-19）

> 压缩后读取本文件即可恢复全部上下文。细节在 `docs/progress/exploration-round6-delivery.md`（含第 6-16 轮完整记录）。

## 任务

用户要求：对 `update_version` 扩展应用做 12h 探索模式 —— 完整测试（含本机 Docker 实测）、自主修复 bug、交付可部署版本。已完成第 6-16 轮。

## 分支与规则

- 分支 `feature/docker-deploy-user-login`；**未经明确确认，绝不 git commit/tag/push**；禁写 upstream；密钥绝不出现在日志/提交/输出里。
- 临时验收账号一律 `qa_` 前缀，用完即删。测试数据用后清理。临时 env 文件（含真实 key）用完立即删除。
- 部署后必须做容器/宿主 md5 全量比对（`DIFF=0` 才算完整）。

## 环境（本机 Docker Desktop）

- 网络 `dsa-delivery-net`；卷 `dsa-multiuser-*`。
- 主应用容器 `dsa-fullqa-main` → `http://127.0.0.1:18030`（镜像 `dsa-main:multiuser`，启动 `python main.py --serve-only --host 0.0.0.0 --port 8000`）
- 扩展容器 `dsa-fullqa-extended` → `http://127.0.0.1:18032`（镜像 `dsa-extended:multiuser`，启动 `python update_version/backend/app.py`）
- 认证共享：`DSA_AUTH_SERVICE_URL=http://dsa-fullqa-main:8000`；扩展把 `/api/v1/auth/*` 代理给主应用。
- 重建镜像：`MSYS_NO_PATHCONV=1 BUILDKIT_SYNTAX=docker/dockerfile:1.7 docker build -f update_version/Dockerfile -t dsa-extended:multiuser .`（BUILDKIT_SYNTAX 绕开 Docker Hub 解析卡顿）
- 容器重建需 env：从旧容器 `docker inspect <old> --format '{{range .Config.Env}}{{println .}}{{end}}'` 导出到 `C:/Users/jww/AppData/Local/Temp/qa_ext.env`（含真实 key，用完即删）。
- 测试：`python -m pytest update_version/backend/tests -q -p no:cacheprovider --timeout=300`（全量约 6-9 分钟）
- 前端：`cd update_version/frontend && npx vue-tsc --noEmit && npm run build`；部署到容器 `docker cp update_version/frontend/dist/. dsa-fullqa-extended:/app/update_version/frontend/dist/`
- 快速部署后端改动：`docker cp <file> dsa-fullqa-extended:/app/update_version/backend/<path>` + `docker restart`

## 已修复（第 6-16 轮，共 9 项 + 监控页签）

1. 验证码 SVG `<text>` 明文 → Pillow PNG（`src/services/captcha_service.py`，Pillow 已入 requirements.txt）
2. 凭据泄漏：异常分类 + `_redact_secrets` + `safe_error_text`（`core/data_source.py`）
3. 大盘复盘无数据假结论（「弱势 30/100」→「数据不足」，读侧归一化）
4. 空 body 触发四榜+LLM（`_require_run_intent` 400）
5. webhook SSRF：任一解析结果私网即拒 + IPv6 + pinned IP 直连（`core/notifier.py`）
6. SMTP host 前缀表漏 IPv6/变形 → `_reject_internal_host` 统一判定
7. 四个删除入口恒 403（query user_id 空串 vs 会话身份）→ `_actor_of()`/`_is_superadmin()`
8. 自选股/历史/模板/定时任务无用户隔离（`update_version/db/history.py` 四表加 `user_id`，旧数据归 `''` 桶，调度器注册用 `user_id=None` 取全部）
9. `market-data` 串行无缓存 18-22s → `fetch_quotes_bulk`（并发+缓存+预算），`is_mock`/`mock_reason` 透传
10. 新增「🩺 监控」页签（MonitorCenterView.vue）接入告警/渠道/审计/LLM 用量/热榜
11. 审计日志横向越权（`/audit/recent`、`/audit/stats` 按会话收窄）
12. 日期校验：详情/删除端点补 `_safe_review_date`，形状+真实日期双重校验
13. 前端：技术分析 Enter 提交、清旧数据、mock 横幅；自选行情渲染；`refreshFast()` 跳过热榜
14. `is_available()` 默认 False 的熔断行为（测试桩必须显式 True）

## 验证状态

- 扩展后端全量：**1131 passed / 3 skipped / 1 xfailed / 0 failed**（第 20 轮最终，`ext_r20f.log`，435s）
- **容器/宿主全量 md5 比对：38 个 backend+db py 文件 DIFF=0 / HOST-MISSING=0**（镜像是精简布局，本就 38 个）
- UI 18 页签：全渲染 OK（Playwright 真实会话冒烟，控制台 0 错误）
- 调度器真实执行：内置任务 + 用户任务
- 导出：Markdown + 真实 PDF
- **真实登录闭环**（curl + DB 签会话，绕 CAPTCHA）：无会话→401；有效会话→auth status 识别 superadmin；admin 建规则→本人 list 可见、alice list 0 条（横向越权防护生效）；删除/停用/清会话后无残留。
- 限流验证：连续 6 次 compile 第 6 次 429；ratelimit/compile/llm_settings 定向 36 passed。
- 监控中心表单：缺规则类型时前端校验拒绝提交（不盲目调后端）。
- 容器部署 9 文件：endpoints_hot、endpoints_v2、db/history、paper_trading、alerts_engine、notifier、ratelimit、llm_router、audit、cron、hyperopt_engine。

## 第 17 轮收尾（共 7 项修复 + 1 自伤修复）

见上方「进行中」1-14。新增测试 17 个：analysis_run_ownership(7)、cron_trigger_ownership(4)、list_scope_empty_string(3)、webhook_ssrf_ipv6(+3)。`test_multiuser_identity.py` 限流打桩修复。

## 第 18 轮收尾（共 4 项修复 + 1 语义精修）

1. **'' 桶语义统一**（6 文件 list 函数 `if user_id:` → `is not None`，行为等价消反模式）。
2. **LLM `base_url` SSRF 严重缺口**：`_reject_ssrf_host` 只对 IP 字面量查 3 硬编码网段，域名解析绕过 + 内网 IP 字面量放行。修为拦云元数据/CGNAT/保留段 + 域名 DNS 任一命中即拒；**精修放行 RFC1918/回环/ULA**（cc-switch 本地代理是合法功能，避免过度修复）。测试 21。
3. **转账归属 fail-open**：`server_uid or payload.user_id` + `if effective_uid:` 跳过，知道 account_id 即可搬空他人账户。改 `_check_resource_owner`。测试 5。
4. **rebalance + llm/usage 横向越权读**：user_id 裸读 query。补 `_read_scope_user_id`。测试 7。
全量 1126 passed。记忆 `dsa-ssrf-granularity-local-llm-proxy`。

## 第 17 轮修复清单（11 项）

归属校验缺口族（1-6）+ place_order 数值护栏（9）+ '' 桶 list 收窄（10）+ 死代码清理（8），详见上方「进行中」。新增测试 14 个：analysis_run_ownership(7)、cron_trigger_ownership(4)、list_scope_empty_string(3)。部署 6 文件到容器（md5 全 OK）：endpoints_hot、endpoints_v2、db/history、paper_trading、alerts_engine、notifier。
11. **CGNAT 段未判私网（SSRF 边缘缺口）**：`_is_private_ip` 只靠 ipaddress 的 is_private 等，Python 3.12 不含 CGNAT `100.64.0.0/10`（云内网/运营商内网常用）→ webhook 可打到该段。修：判定加 `or not addr.is_global`（is_global=False 精确捕获 CGNAT/文档前缀/保留段，公网 8.8.8.8 is_global=True 不受影响）。SMTP `_reject_internal_host` 复用 `_is_private_ip`，自动受益。测试 `test_webhook_ssrf_ipv6.py` +3（CGNAT/link-local 拒 + 公网放行）。SSRF 全套 23 passed、notifier 相关 38 passed。
12. **hyperopt epochs 端点 500**：`epochs=int(payload.get(...))` 在端点先转，`[100]`/`"abc"` 抛 TypeError → 500（service 的 try/except 在调用方转换后才执行）。修：端点 try/except → 400，且校验前移到 strategy 404 之前（参数校验先于资源查询）。E2E：epochs=[100]→400、abc→400、合法值+缺策略→404。
13. **LLM 驱动端点无限流**：扫出 30 个写端点未调 `_require_rate_limit`（归属校验挡他人，但本人账号可无限刷）。高危子集是烧 token 的：`POST /backtest/strategies/{id}/compile`（调 LLM 编译）+ `POST /settings/llm/test`（真实 LLM 请求）。修：两端点加 `_require_rate_limit`，LIMITS 表加 `compile:(5,60)`、`llm/test:(10,60)`。验证连续 6 次 compile 第 6 次 429。其余 28 个多为轻量 CRUD/已拒 falsy，非高危不动。
14. **限流改动破坏既有测试**（自伤已修）：`test_multiuser_identity.py` 用 `SimpleNamespace` 假 request 直调 compile 端点，无 `.client` → `get_client_ip` AttributeError。按 TDD 修测试（补 client + monkeypatch 限流），不削生产护栏。教训写入记忆 `dsa-ratelimit-fake-request-stub`。

**UI 真实冒烟**（Playwright + DB 签会话注入 cookie）：18 页签全渲染、监控中心完整（告警/触发/审计/渠道计数 + 22 条审计归属正确）、新建规则表单缺类型时前端校验拒绝提交（不盲目调后端）、控制台 0 错误。会话/cookie/DB 会话已清。

第 17 轮共 7 项修复。全量见「验证状态」。已排查非缺陷：单股 mock 回退有 `offline_fallback:True` + pass_reason/summary 明确标注合成数据（非静默降级，前端 ResultTable 渲染 pass_reason 含警示）。

## 进行中

第 16 轮全量：**1057 passed / 0 failed**。第 17 轮全量：**1064 passed / 3 skipped / 1 xfailed / 0 failed**（326s，含 7 新增归属回归）。第 17 轮归属缺口族修复完成，容器已同步部署。

## 第 17 轮成果（进行中）

真实缺陷（归属校验缺口的收尾——隔离改造只改了读侧，写/删/对比/触发被漏）：

1. **分析记录写入丢归属**：`save_analysis_run` 两个调用点（同步 `/hot-analysis/run` L354、async watcher `_persist_async_result`）都不传 `user_id` → 登录用户跑的分析落进 `''` 桶，本人历史查不到。修：同步路径传 `_request_owner(request)`；async 把身份随 `_watch_main_task_persist` 参数带入。
2. **`POST /hot-analysis/compare` 越权读**：用 `get_analysis_run(id)` 无 user_id → 已知他人 run_id 即可读其完整结果。修：端点加 request，传收窄身份。
3. **`DELETE /hot-analysis/history/{run_id}` 越权删**：`delete_analysis_run` 无 user_id。修：db 加可选 user_id（None=内部不收窄），端点收窄。
4. **`POST /hot-analysis/scheduled-tasks/{id}/run` 越权触发**：无 request、无校验 → 已知他人 task_id 即可触发其任务（消耗对方 LLM 额度）。修：`get_scheduled_task` 加 user_id，端点加 request + 收窄。
5. **`DELETE /hot-analysis/scheduled-tasks/{id}` 越权删**：同上。修：`delete_scheduled_task` 加 user_id，端点收窄。
6. **`POST /cron/trigger/{job_id}` 越权触发**：无归属校验 → 已知他人 job_id（用户自定义字符串，非随机 token）即可触发其任务。修：端点先查 job + `_check_resource_owner(request, None, job.user_id)`。新增 `test_cron_trigger_ownership.py`（4 个：本人OK/他人403/不存在404/超管跨用户）。
7. 新增辅助 `_owner_scope_or_none(request)`：有会话→`_request_owner`，无会话（本地模式）→None 不收窄。统一 4 处端点的收窄逻辑。
8. 清理死代码 `get_runs_for_compare`（`db/history.py`，无生产调用）。
9. **place_order 非数值输入 500**：`quantity=[100]`/`price="abc"` 时 `<=`/`float` 抛 TypeError → 端点 500。新增 `_coerce_finite_number`（list/dict/NaN/inf/不可解析 → ValueError 400；quantity 归一为整数股数；数字字符串接受）。E2E 实测 list quantity→400、str price abc→400、str quantity→200。测试账户 92 已删。
10. **list 端点对 '' 桶用户漏收窄**：`list_rules`/`list_triggers`/`list_logs` 用 `if user_id:`，`""`（`_request_owner` 对 '' 桶/本地模式返回值）是 falsy → 跳过 WHERE 读全表。改 `if user_id is not None:`（None=内部/超管全表；""='' 遗留桶；其余=该用户）。新增 `test_list_scope_empty_string.py`（3 项）。**排查 6 处同构非缺陷**：audit.list_recent / cron.list_user_jobs / llm.get_usage_summary / notifier.list_channels / hyperopt.list_runs / paper.list_accounts —— 它们的端点要么显式拒 falsy effective（cron/user-jobs 1284）、要么普通用户 id 非空正确收窄、要么 superadmin "" query 本就想要全表；'' 桶语义只影响 alerts/notifications 这三处（经 `_request_owner` 返回 `""`）。

已排查**非缺陷**（归属完整）：paper 账户系列（delete/overview/orders/trades/snapshot 均 owner check）、`backtest/strategies/{id}`、`community/profile/{user_id}`（本就是公开社区资料）、`cron/user-jobs/{job_id}` DELETE（已有 `_check_resource_owner`）。

回归测试：`test_analysis_run_ownership.py`（7 个）+ `test_cron_trigger_ownership.py`（4 个）。定向 132+14+4 passed。容器已部署三文件（endpoints_hot / history / endpoints_v2，md5 全 OK）。

已排查**非缺陷**（归属完整）：`hyperopt_run`（run/apply/epochs 均 `_session_user_id`+`_check_resource_owner`）、`shared_report`（community 全路径带 owner）、社区 follow/unfollow（`_check_resource_owner` 认证模式下只认会话身份）。

## 继续探索的方向（第 17+ 轮候选）

- 未深挖：`cron/user-jobs` 前端无入口（后端已修好但 UI 没接）；`analysis_runs` 写入端（`save_analysis_run`）是否所有调用点都传了 user_id；`hyperopt_run`/`shared_report` 的归属；社区 follow/unfollow 的真实流程；定时任务「立即运行」按钮；监控中心新建渠道后 webhook 真实发送闭环；前端 v1 路径 `/api/v1/hot-analysis/*` 与 v2 的一致性。
- 每次发现后：写回归测试（注意 conftest 的 sys.path、别在收集期 import app、test 隔离用不同 code、adapter 需显式 is_available=True）、容器内实测、跑全量、重建镜像、md5 比对、清理测试数据与 qa_ 账号、更新文档（exploration-round6-delivery.md + CHANGELOG + INDEX）。

## 关键陷阱备忘

- Git Bash `/tmp` 与 Python 路径不一致：写临时文件用 `C:/Users/jww/AppData/Local/Temp/`
- 终端 GBK：中文断言输出会乱码，用 `sys.stdout = io.TextIOWrapper(..., encoding='utf-8')`
- Playwright MCP 在 testclient 进程里的 `run_code_unsafe` 不能用 require；cookie 注入用 `context.addCookies`
- 视觉模型可能拒绝识别 CAPTCHA（安全策略）—— 这正是 PNG 修复有效的证明；测试用管理员创建的账号 + `src.auth.create_user_session` 直接签 token

## 第 18 轮（进行中）

统一 `if user_id:` falsy 反模式（Round 17 判非缺陷的 6 处，行为等价但消除隐患）：
audit.list_recent、llm.get_usage_summary、notifier.list_channels、hyperopt.list_runs、
paper.list_accounts、cron.list_user_jobs —— 全改 `if user_id is not None:`。
新增 `test_list_scope_round18.py`（4 项：audit/channels/paper/cron 的 '' 桶语义）。
部署 6 文件 md5 全 OK。266 模块测试 passed。

## 第 18 轮成果

1. **统一 '' 桶语义（6 处）**：audit/llm_router/notifier.list_channels/hyperopt.list_runs/paper.list_accounts/cron.list_user_jobs 的 `if user_id:` → `is not None`。测试 `test_list_scope_round18.py`(4)。
2. **LLM base_url SSRF 严重缺口**：`_reject_ssrf_host` 只对 IP 字面量查 3 个硬编码网段——域名解析到内网绕过（`169.254.169.254.nip.io`）、内网 IP 字面量（10/192.168/127）不在网段也放行。超管可让 LLM 请求打任意内网并读响应（含云元数据凭据）。修：统一 `_is_private_ip`（含 CGNAT/IPv6，复用 notifier）+ 域名 DNS 任一私网即拒。测试 `test_llm_base_url_ssrf.py`(17)：内网字面量/IPv6/CGNAT/localhost/混合解析拒，公网 OpenAI/DeepSeek 放行，解析失败 fail-soft。
3. 部署 7 文件（md5 全 OK）。模块测试 266 passed、SSRF 17 passed。全量 r18: 1093 passed。

## 第 18 轮补充：SSRF 粒度精修（避免过度修复）

第一版给 `_reject_ssrf_host` 套了 notifier 的 `_is_private_ip`，把 `127.0.0.1` 也拒了——
但 cc-switch 本地代理（`127.0.0.1:15721`）是文档支持的合法功能，超管将再也无法配置
本地 LLM 代理。**防护强度看攻击面，不是越严越好。**

精修语义：拦云元数据（含 AWS `fd00:ec2::/64`，需显式网段优先——它落在 ULA 私有段内，
光看「是 ULA」会误放）/CGNAT/链路本地/保留/组播；放行 RFC1918/回环/ULA。
域名 DNS 解析任一命中即拒；解析失败 fail-soft 放行（离线/内部 DNS）。

测试 `test_llm_base_url_ssrf.py` 精修为 21 项：云元数据/CGNAT/AWS-IPv6/组播/保留拒，
公网 OpenAI/DeepSeek + RFC1918/回环/ULA/host.docker.internal 放行，混合解析拒，解析失败 fail-soft。
记忆 `dsa-ssrf-granularity-local-llm-proxy`。

## 第 18 轮补充2：转账归属 fail-open（已修）

`POST /paper/transfer` 归属校验用 `server_uid or payload.user_id` + `if effective_uid:` 跳过——
认证模式下 `request.state.user_id`（旧 X-User-Id 字段，前端不发）为 None，回落到可伪造的
payload.user_id；两者都空时直接跳过校验，知道 account_id 即可搬空他人账户。
修：改用 `_check_resource_owner`（有会话只认会话身份，无会话本地模式才回落 payload）。
E2E：alice→bob 403；测试 `test_paper_transfer_ownership.py`(5：本人OK/他人403/payload冒充403/超管跨/缺失404)。测试账户 93/94 已删。

第 18 轮共 3 项修复：'' 桶统一(6文件) + LLM base_url SSRF + 转账归属。

## 第 18 轮补充3：两个读端点横向越权（已修）

系统性扫描「user_id 裸读 query 且无归属校验」的读端点（`user_id in sig` 且无 scope/owner/current_user）：
- `POST /portfolio/rebalance`：user_id 裸读 query → `?user_id=bob` 读 bob 全部持仓与市值。修 `_read_scope_user_id`。
- `GET /llm/usage`：连 request 参数都没有 → `?user_id=bob` 看 bob token 消耗/费用 CNY。修：加 request + `_read_scope_user_id`。
排查 `community/profile/{user_id}`（公开社区资料）合理；endpoints_hot 全用 `_request_owner` 干净。
测试 `test_rebalance_scope.py`(7：rebalance×4 + llm_usage×3)。
全量 r18e: 1123 passed。

第 18 轮共 4 项修复：'' 桶统一(6文件) + LLM base_url SSRF + 转账归属 + rebalance/llm_usage 收窄。

## 第 18 轮补充4：llm/usage 收窄 + 前端兼容性确认

`GET /llm/usage` 前端 MonitorCenterView 调 `v2Http.get('/llm/usage')` 不传 user_id →
`_read_scope_user_id(request, None)` 返回本人 id，行为兼容无破坏。
rebalance 前端无调用。
测试 `test_rebalance_scope.py` 扩到 7 项（rebalance×4 + llm_usage×3）。
容器全量 md5 DIFF=0（所有改动文件已同步）。

## 第 19 轮（进行中）

**分析任务 status/cancel/stream 无归属校验**：主项目 `_tasks` 不存 user_id（架构限制），
task_id 随机 48bit 但可能经日志/SSE 泄漏。修：v2 侧 `_TASK_OWNER` 映射（run-async 时记，
带 TTL 48h + 容量上限惰性清理防内存膨胀），status/cancel/stream 调 `_check_task_owner`
收窄，不匹配 404 不泄露存在性；未追踪（本地模式/老任务）放行兼容。
测试 `test_task_ownership.py`(5：本人OK/他人404/未追踪放行/TTL清理/容量淘汰)。
hot 相关 140 passed。

## 第 19 轮补充：容器内跨用户 E2E 验证

真实会话（DB 签 superadmin + alice token，绕 CAPTCHA）在容器 18032 验证 Round 18 修复：
- alice `POST /portfolio/rebalance?user_id=<admin>` → **403**
- alice `GET /llm/usage?user_id=<admin>` → **403**
- alice 查自己 rebalance → 200
- superadmin 查 alice rebalance → 200（跨用户审计）
测试会话/alice 账号已清理（is_active=0、sessions 删 5 条）。

## 第 20 轮（进行中）

**应用关闭不清理后台任务**：lifespan 只 `cron_mod.shutdown()`，`_BACKGROUND_TASKS`
（run-async 落库 watcher 的 asyncio task）与 `_spawn_scheduled_watcher` 守护线程不清理——
进程退出时进行中的落库 watcher 被静默丢弃，分析结果丢失。修：lifespan shutdown 时
`for t in _BACKGROUND_TASKS: t.cancel()`。部署 app.py，验证：启动 `update_version started`
正常，SIGTERM 优雅停机 `update_version stopped` + `Application shutdown complete`。

## 第 20 轮补充：审计身份可伪造（已修）

`POST /deep-research` 的审计记录用可伪造的 `payload.user_id`——alice 跑的研究可记到
bob 名下，审计日志失去追责意义。修：改 `_actor_of(request, payload.user_id)`（会话优先，
无会话本地模式回落 payload）。扫描确认这是唯一一处 audit 用 payload.user_id 的地方，
其它审计调用都已用会话身份。deep_research/audit 定向 90 passed。

## 第 20 轮收尾

1. **应用关闭不清理后台任务**：lifespan 只 `cron_mod.shutdown()`，`_BACKGROUND_TASKS`
   （asyncio 落库 watcher）进程退出时被静默丢弃。修：shutdown 时统一 cancel。
   验证：启动正常、SIGTERM 优雅停机日志完整。
2. **审计身份可伪造**：`POST /deep-research` 审计用可伪造 `payload.user_id`。
   修：`_actor_of`（会话优先）。扫描确认唯一一处。
部署 app.py + endpoints_v2.py（md5 OK）。
排查非缺陷：localStorage 只存分析参数（无敏感）；前端 markdown 全用 `{{ }}` 文本插值
（Vue 自动转义，无 v-html/XSS）；share token `secrets.token_urlsafe(12)` ~72bit 防枚举；
导出是 PDF/MD 无 CSV 公式注入面；get_client_ip 取 XFF 最右跳防伪造。

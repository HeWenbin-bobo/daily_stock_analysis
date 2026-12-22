# update_version — 可上线的产品级股票分析平台

把原项目从「手动触发的工具脚本」升级为「产品化的 Web 应用」。

## 与 update_version 的差异

| 维度 | update_version (v1) | update_version (v2) |
|---|---|---|
| **后端** | 复用主项目 `api/v1/endpoints/hot_analysis.py` | **独立的 FastAPI** 应用（端口 8002） |
| **数据库** | SQLite `history.db` | 新增 16 张表（异动/推送/回测/模拟盘/社区/组合/审计/llm_usage） |
| **定时任务** | 仅手动触发 | **APScheduler 持久化**（4 个内置任务 + 用户自定义） |
| **通知** | API 字段有 webhook_url 但未实现 | **4 通道推送**（企业微信/钉钉/邮件/Server酱）+ 模板 + 重试 |
| **异动监控** | 无 | **8 种规则引擎**（开盘涨幅/尾盘/连续放量/MA 突破/量比/北向资金/涨跌停） |
| **策略回测** | 无 | **LLM 翻译 + MA/MACD/RSI/量比 + 止盈止损 + 7 大指标** |
| **模拟盘** | 无 | **虚拟账户 + T+1 结算 + 排行榜 + 账户间转账** |
| **社区** | 无 | **公开榜单 + 短链分享 + 关注 + profile** |
| **数据可视化** | 表格 | **K 线 / 热力图 / 资金流向**（ECharts 按需懒加载） |
| **数据源** | akshare | **akshare 主 + baostock fallback + Finnhub（美股日 K，可选）+ 健康度 + 60s 缓存** |
| **LLM** | 单源直调 | **多模型路由**（DeepSeek/Qwen/OpenAI）+ mock fallback + 用量统计 |
| **组合管理** | 无 | **持仓 + 盈亏 + 行业饼图 + 3 重风险预警** |
| **合规安全** | 无 | **Fernet 加密 + 审计日志 + 限流 + 安全头 + 强制风险提示** |
| **前端 tab** | 8 个 | 9 个（新增 📈 可视化） |

## 目录结构

```
update_version/
├── backend/
│   ├── app.py                  # FastAPI 入口（端口 8002）
│   ├── core/
│   │   ├── crypto.py           # Fernet 加密 + 脱敏
│   │   ├── audit.py            # 审计日志
│   │   ├── ratelimit.py        # 滑动窗口限流
│   │   ├── security_headers.py # 安全头 + 风险提示
│   │   ├── cron.py             # APScheduler + 持久化
│   │   ├── data_source.py      # akshare / baostock fallback
│   │   ├── llm_router.py       # deepseek/qwen/openai 路由
│   │   └── notifier.py         # 4 通道推送 + 模板 + 重试
│   ├── modules/
│   │   ├── alerts_engine.py    # 8 种异动规则
│   │   ├── backtest_engine.py  # LLM 翻译 + 指标 + 回测 + 策略对比
│   │   ├── paper_trading.py    # 模拟盘 + 排行榜 + 转账
│   │   ├── community.py        # 榜单 + 分享 + 关注
│   │   └── portfolio.py        # 持仓 + 风险预警
│   ├── api/
│   │   ├── endpoints_v2.py     # 50+ 端点（/api/v2/*）
│   │   └── endpoints_hot.py    # 30+ 端点（/api/v2/hot-analysis/* + /api/v2/market-review/*）
│   ├── db/
│   │   ├── schema.sql          # 16 张新表
│   │   └── migrate.py
│   ├── data/
│   │   └── v2_dev.db           # SQLite
│   └── tests/
│       └── test_phase*.py      # 12 个测试文件（161 个测试）
├── frontend/
│   └── src/components/
│       ├── AdvancedViz.vue     # K 线 + 热力图 + 资金流向（ECharts）
│       ├── MarketReviewView.vue
│       ├── SingleStockInput.vue
│       ├── HistoryView.vue
│       ├── CompareView.vue
│       ├── WatchlistView.vue
│       ├── TemplatesView.vue
│       ├── ScheduledTasksView.vue
│       └── ... (从 update_version 复制的所有组件)
├── services/
│   └── market_review_service.py  # 大盘复盘业务逻辑（v1 沿用）
├── db/
│   └── history.py              # SQLite CRUD（v1 沿用）
└── logs/                       # 日志目录
```

## 启动方式

### Docker（推荐，前后端同一进程）

```bash
docker compose -f ./update_version/docker-compose.yml up -d --build
```

访问 http://localhost:8002 —— 前端由后端进程直接托管，不需要另起 Vite。
首次访问会先跳转到登录页并设置管理员密码；登录成功后回到扩展主页面。
认证默认开启，扩展端复用主应用的密码哈希与签名会话 Cookie：

  - Compose 将主应用 `../data` 只读挂载到 `/app/data`，共享账户库 `auth_accounts.db`；
  扩展端不会自行创建用户或修改密码，这些写操作只由主应用认证接口完成。
- `DSA_AUTH_SERVICE_URL` 默认指向 `http://host.docker.internal:8000`，扩展端
  同源转发 `/api/v1/auth/*`，因此 8002 的 Cookie 可直接用于扩展页面和 API。
- 必须先启动主应用 Web 服务；扩展端只读挂载不能替代主应用的认证写入。
  如需独立部署，设置 `DSA_AUTH_SERVICE_URL` 为主应用的内部地址，或使用同一域名下的反向代理。
- 仅限受控本地/API 部署可显式设 `ADMIN_AUTH_ENABLED=false`；公网不要关闭认证。
- 登录后服务端身份为已认证管理员，调用方自填的 `X-User-Id` 不再构成认证边界。
  `_check_resource_owner()` 仍是资源归属一致性检查，不等同于多用户授权系统。

- 镜像内同时包含主项目的 `src/`、`api/`、`data_provider/`、`bot/`、`strategies/`：
  `backend/api/endpoints_hot.py` 靠 `Path(__file__).parent.parent.parent.parent`
  反推仓库根来复用主项目模块，所以目录层级必须与仓库一致，不能只 COPY
  `update_version/`。其中 `bot/` 是硬依赖（`src/notification.py` 顶层 import
  `bot.models`），`strategies/` 是 agent 技能目录。
- 需要持久化的是三个部分：
  - `backend/data/`（`v2_dev.db`、`stock_analysis.db`、`.encryption_key`、
    `.llm_usage_hmac_secret`、`llm_settings.json`）
  - `data/`（`history.db`）
  - `reports/`、`logs/`：主项目模块按**仓库根**写路径，不看
    update_version 的目录约定（`NotificationService.save_report_to_file` → `/app/reports`）。
    主项目业务数据库通过 `V4_MAIN_DATABASE_PATH=/app/update_version/backend/data/stock_analysis.db`
    与只读的 `/app/data` 认证目录分离；不挂载时组合账户/交易/用量统计/ETF 报告在容器重建后全部丢失。
  全部已挂载并被 `.dockerignore` 排除，不会进镜像层。
- 镜像额外装了 `optuna`（`endpoints_v2` 模块级 import `hyperopt_engine`）与
  `reportlab` + `fonts-wqy-zenhei`（主项目 PDF 导出的硬编码字体路径），
  三者主项目本身都不需要，因此不写进 `requirements.txt`。
- 镜像是**自检**的：`docker build` 最后会跑两段导入冒烟（主项目链 / backend
  链各一个进程，因为两边都有 `api` 包会互相遮蔽）。缺 `bot/`、缺主项目模块
  这类问题会在构建阶段失败，不用等上线后端点 500。
- 与主应用一致的两处挂载：`../strategies`（只读，改技能 YAML 不用重建镜像）
  与 `../longbridge_tokens`（OAuth token 缓存；该目录已在 `.dockerignore`
  中排除，凭据不进构建上下文）。
- 不需要 Playwright/Chromium：同花顺热度榜直接解析服务端渲染的静态 HTML
  （`data_provider.hot_lists.parse_ths_rank_html`）。若页面将来改成前端渲染，
  `fetch_ths_hot` 会自动尝试 Playwright（需自行在镜像里装 chromium），
  再回退到 akshare 历史接口。

### 后端（本地开发）

```bash
cd update_version/backend
python -m db.migrate              # 建表
python app.py                     # 端口 8002（V4_PORT 可覆盖）
```

### 前端

```bash
cd update_version/frontend
npm install                      # 首次
npm run dev                      # 端口 5174（被占用时自动 +1）
```

前端访问：http://localhost:5174

> 本地开发时后端**没有** `frontend/dist` 就会跳过静态托管，只提供 API；
> 这是预期行为，前端仍走 Vite 的 `/api` 代理。

## API 端点（共 80+）

### v2 新功能端点（`/api/v2/*`）

**通知推送**
- `GET/POST/DELETE /notifications/channels`
- `POST /notifications/test`（限流 5/min）
- `GET /notifications/logs`

**异动监控**
- `GET /alerts/rule-types`
- `GET/POST/PUT/DELETE /alerts/rules`
- `POST /alerts/scan` / `GET /alerts/triggers`
- `POST /alerts/rules/bulk-toggle` ★

**策略回测**
- `GET/POST/DELETE /backtest/strategies`
- `POST /backtest/strategies/{id}/compile`
- `POST /backtest/run`（限流 5/min）
- `GET /backtest/results`
- `POST /backtest/compare-results` ★

**模拟盘**
- `POST /paper/accounts` / `GET /paper/accounts` / `DELETE`
- `POST /paper/accounts/{id}/orders`
- `GET /paper/accounts/{id}/trades`
- `POST /paper/accounts/{id}/snapshot`
- `GET /paper/leaderboard`
- `POST /paper/transfer` ★

**社区**
- `GET /community/hot-list` / `POST /community/hot-list/refresh`
- `POST /community/shares` / `GET /community/shares/{token}`
- `POST /community/follow` / `unfollow`
- `GET /community/profile/{user_id}`

**组合管理**
- `POST/GET/DELETE /portfolio/holdings`
- `GET /portfolio/overview`
- `GET /portfolio/report`

**基础设施**
- `GET /data/health` / `GET /data/quote` / `GET /data/kline`
- `GET /llm/usage` / `POST /llm/chat`
- `GET /cron/jobs` / `POST /cron/trigger/{job_id}`
- `GET /audit/recent`

### v1 兼容端点（`/api/v1/*`，挂同一 router）

- `/api/v1/hot-analysis/*`（单股/四榜/历史/自选/模板/定时）
- `/api/v1/market-review/*`（生成/取/列表/导出/对比/批量/latest）

### 美股与股票搜索（从 `stock_analysis/v1` 并入）

- `GET /api/v2/technical/search?q=`：代码前缀 / 中文名 / 拼音搜索，返回 `{items:[{code,name,market}]}`，上限 20 条。
- 美股日 K 走 Finnhub：设置 `FINNHUB_API_KEY` 后生效（免费档 60 calls/min），未配置时自动跳过。美股非日线周期与取数失败返回空，不会返回 A 股形态的合成数据。

## 测试

```bash
cd update_version/backend
for t in tests/test_phase*.py tests/test_audit_round1.py; do
  python -X utf8 "$t"
done
```

| 测试套件 | 数量 | 状态 |
|---|---|---|
| Phase 1-12 smoke + e2e | 148 | ✅ |
| Audit round 1 新功能 | 13 | ✅ |
| **总计** | **161** | **161/161 ✅** |

## 关键技术决策

### 1. APScheduler 模块级函数引用 + 全局 listener
APScheduler 持久化要求函数是 module-level named function（不能 lambda/closure）。listener 全局挂一个捕获所有 job 状态写 cron_run_log。

### 2. Fernet 加密 webhook / 持仓成本
`encrypt_str` 加密存储到 DB，list API 返脱敏（`mask_sensitive`）。

### 3. LLM 路由自动选模型 + mock fallback
按 task_complexity 选 provider：无 API key 自动降级到 mock，保证测试不依赖外部。

### 4. 回测 DSL（LLM 编译目标）
支持指标 ma/ema/macd/rsi/volume_ratio/close + 6 个比较运算符 + 止盈止损 + 持有天数。

### 5. 风险预警三重门
单股 > 30% / 行业 > 60% / 总亏损 > -20% → 触发。

### 6. 模拟盘 T+1 结算
每日 15:30 cron 触发 `settle_daily()`，排行榜按最新快照 total_equity 降序。

### 7. v2 backend 复用 v1 endpoint 函数
通过 `sys.path.insert + 清 sys.modules['api.*'] + 普通 import` 让 v2 backend 能复用主项目的 `api.v1.endpoints.hot_analysis.analyze_single_stock` 等函数。

### 8. v1 兼容 alias
前端用 `/api/v1/hot-analysis/*`，v2 后端**同时挂 v1 + v2 两个前缀**（同一个 router），避免改前端调用路径。

## 运维注意：定时任务的补跑语义

容器停机期间错过的 cron 触发**不会补跑**，只有大盘复盘有专门的启动补跑：

| 任务 | 停机期间错过 | 说明 |
|---|---|---|
| 每日大盘复盘 | **会补跑**（当天） | `catchup_market_review_on_startup()`：交易日 + 已过 10:00 + 当天无非失败记录 → 异步跑一次 |
| 用户定时任务（`cron_user_jobs`） | 不补 | 重启时 `register_user_cron_jobs()` 用 `replace_existing=True` 重置 `next_run_time` 到下一个时间点 |
| 内置任务（异动扫描/结算/榜单/清理） | 不补 | 同上；且各任务自身带交易日 guard |

原理解释：`job_defaults` 里配了 `misfire_grace_time=300`（错过 5 分钟内可补），
但重启时所有任务都会经 `_schedule_job()` 重新注册，`replace_existing=True`
会把 `next_run_time` 重算到未来 —— 所以实际上不会触发补跑。

**这是有意的取舍**：避免容器停机一整天后，重启瞬间并发跑几十个任务
（每个都可能拉行情、调 LLM），把 Web 线程池和上游配额打满。
需要"停机期间也要跑"的任务，请显式实现补跑逻辑（参考大盘复盘的写法）。

## 运维注意：SQLite 连接与文件描述符（fd）

`sqlite3.Connection` **不会**因为引用消失就释放 fd。容器内实测：变量被丢弃后
fd 数量不降，只有显式 `gc.collect()` 才归 0。每条连接占 **2 个 fd**
（数据库文件 + `-wal`）。

这意味着「`conn = get_conn()` 用完不管」在本项目里是**真泄漏**，不是理论风险。
实测过的几个点（均已修复）：

| 位置 | 触发频率 | 实测现象 |
|---|---|---|
| `core/cron.py` 的 job listener | 每次 cron 执行 | 生产每天约 76 次 |
| `modules/community.py` 热榜 | 首页/社区页轮询 | 40 次请求 fd 17→89，12s 不回落 |
| `core/audit.py` `record()` | **每个写请求** | `/audit/recent` 每次 +1 |
| `core/data_source.update_health()` | 每次行情/K线调用 | 堆积最多的来源 |
| `api/endpoints_hot.py` 的两处 `new_event_loop()` | 分析失败时 | 每个未关闭 loop 占 **3 个 fd** |
| `call_with_timeout` 放弃的线程 | 上游挂起时 | 线程仍持有 HTTP 连接（akshare 单次最坏 197s） |

**排查手法**（不要靠猜）：

```bash
# 1) 容器内取基线
docker exec dsa-v2 sh -c 'ls /proc/1/fd | wc -l'
# 2) 打流量
for i in $(seq 30); do curl -s -o /dev/null "http://localhost:8002$EP"; done
# 3) 再数一次；增长量 / 请求数 = 每请求泄漏几个 fd
docker exec dsa-v2 sh -c 'ls /proc/1/fd | wc -l'
```

注意 `/proc/<pid>/fd` 属主是容器内的运行用户，要 `docker exec -u dsa ...`
才能 `readlink` 看具体指向。

写入侧统一用各模块的 `_conn()` 上下文管理器（`core/audit.py`、`core/notifier.py`、
`modules/community.py` 等），或 `db.migrate.get_conn()` + `try/finally`。
`tests/test_phase99_conn_leak_sweep.py` 会用 AST 扫全后端，拦住新写的漏网路径。

## 跳过的项

> 这一节区分「不需要做」「做不了」「以后要做时怎么做」。凡是 Docker 部署相关
> 且确实需要的，都已在镜像/compose 里落实（见上一节），这里只留真正的边界。

- **多用户账号体系**：默认开启管理员登录；唯一超级管理员 `admin` 在系统设置的用户管理中创建普通账号，系统不开放公开注册。登录和管理员创建用户都需要一次性图片验证码。
  - 扩展端策略创建、回测和 Hyperopt 写操作绑定当前会话；旧版无 UI 身份字段的兼容调用只在显式关闭认证时保留。
  - 读接口按会话限定范围：策略、回测结果、参数优化、模拟盘账户、组合持仓与快照、异动规则与触发、通知渠道与日志只返回当前用户数据；索取他人 `user_id` 返回 403，超级管理员可跨用户查看。升级前 `owner_id` 为空的旧组合账户只对超管可见。
  - 写接口同样以会话为准：通知渠道、异动规则、模拟盘账户与下单、组合持仓与交易、资金流水、社区分享不能写入他人空间（超管除外）。
  - 组合页提供「入金/出金」（`POST /api/v2/portfolio-p0/cash-ledger`）。买入只扣现金，因此不先入金时现金会为负，页面会给出提示而不是当作数据异常。
  - 资金流水与交易沿用主项目上限：金额/数量 ≤1e12、价格与费用 ≤1e9；参数优化返回 `n_trials` / `early_stopped`，实际轮次可少于请求值。
  - 用户密码以 Argon2id 哈希存储（旧 PBKDF2 哈希登录时透明升级），Cookie 只包含不透明随机会话令牌；服务端保存令牌哈希并支持独立注销。
  - 禁用、重置密码或删除普通用户后，其旧会话立即失效；超管不能删除、禁用或降级。
  - 普通用户可登录使用业务页面，用户管理与全局系统设置仅超管可访问。
  - 扩展端通过 `/api/v1/auth/*` 复用主应用登录与用户管理接口，Cookie 在 8002 同源签发。
  - 身份来自可撤销会话，不能通过自填 `X-User-Id` 冒充其他账号。
  - 本功能不自动重写历史业务数据归属；策略、回测、模拟盘、组合、异动与通知的读接口已按会话配对数据。共享资源（大盘复盘、全局 LLM 设置、缓存清理、参数优化清理、全局 cron 视图）在认证启用时仅超管可写/可管理；`cron/run-log` 普通用户仅见自己的任务日志。扩展端不宣称完成全表多租户隔离。
- **Playwright / Chromium**：**已不再需要**。同花顺热度榜改为直接解析服务端
  渲染的静态 HTML（三个 rank 页实测每页 50 行、GBK），`parse_ths_rank_html`
  覆盖解析，容器内实测抓到 131 只。镜像因此不需要 Chromium（省 ~400MB）。
  *若页面将来改成前端渲染*：`fetch_ths_hot` 会自动降级到 Playwright，
  届时在 Dockerfile 里加 `pip install playwright && playwright install --with-deps chromium`
  并接受镜像体积增长即可，无需改业务代码。
- **PostgreSQL 迁移**：开发/单机用 SQLite（`v2_dev.db` + `history.db`）。
  *补齐方式*：`db/migrate.py` 的 `get_conn()` 是唯一连接入口，改为返回
  SQLAlchemy engine 的 Connection 即可；注意 APScheduler 的
  `SQLAlchemyJobStore(url=...)` 需同步改 `postgresql://`。并发写场景
  （多副本）在此之前不要横向扩容。
- **Tushare Pro / eFinance 直连**：骨架已在，实际只跑 akshare 主源 +
  baostock fallback。`efinance` 已随 requirements 安装且缓存目录已修权限
  （见 Dockerfile），配 key 后可直接启用；*Tushare* 仅需在 `.env` 填
  `TUSHARE_TOKEN`，主项目 fallback 链会自动接管。
- **Webhook 实际推送**：v2 自带 4 通道推送（企业微信/钉钉/邮件/Server酱），
  模板/重试/日志已就绪，缺的只是可用的 webhook URL/key。
  *补齐方式*：`POST /api/v2/notifications/channels` 写入即可，无需改镜像。
  主项目 `src/notification.py` 的飞书/Telegram 通道未接入 v2（v2 有自己的
  `core/notifier.py`），需要时按同一模板加一个 channel 实现。
- **LLM 调用真限流**：`MAX_ANALYSIS_ATTEMPTS=6` + 5min 节流已能抗滥用；
  多用户并发时*建议*接入主项目 `src/llm` 的配额实现，而非再写一套。
- **wkhtmltopdf / 分享图**：**确认不需要**。v2 只调
  `StockAnalysisPipeline.analyze_stock()`（实测该函数 0 处通知/图片调用），
  不走 `process_single_stock()` 的推送链路；PDF 走 reportlab（已装）。
  *若将来要在 v2 里发分享图*：镜像需补 `wkhtmltopdf` + `fonts-noto-cjk`，
  并在 compose 里挂载 `reports/`（已挂）。
- **Longbridge OAuth**：镜像与 compose 已按主应用配置好
  `../longbridge_tokens:/home/dsa/.longbridge` 与 entrypoint 权限修复。
  未启用只是因为根 `.env` 里没填 `LONGBRIDGE_*`。填写后无需重建镜像。

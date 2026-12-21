# 探索模式第 5 轮：扩展应用缺陷修复记录（2026-11-14）

> 分支 `feature/docker-deploy-user-login`，本机 Docker Desktop 实测。
> 全量测试：**946 passed / 2 skipped / 1 xfailed**；16 个页签 UI 遍历无 console 错误、无失败请求；容器内 5xx = 0。

## 本轮发现并修复的缺陷

### 1. 数据源降级不可诊断（高）

**现象**：技术分析页显示「当前为沙箱/离线环境，展示的是合成数据」，但真实原因是
`32 abandoned upstream calls still running (limit 32)` —— 被放弃的超时线程占满了上限，
akshare / baostock / finnhub 三个源全部被跳过，接口静默返回合成 K 线。

**影响**：运维看到「沙箱」会去查网络，而实际问题在线程上限；且没有任何接口能回答
「为什么现在是假数据」。

**修复**：
- `core/data_source.py` 新增 `last_source_error()` / `_record_source_error()` / `_clear_source_error()`，
  记录最近一次全源失败的原因，成功后清空。
- mock K 线载荷挂 `degrade_reason`，`/api/v2/data/health` 增加 `last_error`、
  `abandoned_calls`、`abandoned_limit`。
- 技术端点响应增加 `mock_reason`，前端横幅显示真实原因而非「沙箱」。
- 回归：`tests/test_datasource_degrade_reason.py`（5 项）。

### 2. 无盘面数据却给出"弱势"结论（高）

**现象**：`2026-11-14` 的大盘复盘状态是 `degraded`、所有宽度字段为 0
（上涨 0 / 下跌 0 / total 0），却输出「弱势｜30.0/100」。
根因：`_compute_signals` 把 `advance_ratio=0` 当成极端看空，从 50 分扣 20 → 30。

**影响**：把"抓取失败"包装成一个看起来可信的看空结论，比不给结论更危险。

**修复**：
- 无 `total` 时不评分：返回 `{available: false, score: null, tag: "数据不足"}`。
- `status` 改为以**盘面宽度**可用为准（此前 `bool(indices) or bool(stocks)` 会让
  「只有指数没有宽度」也算 ok）。
- `summary` 与 `_render_markdown` 不再印 `0/100`。
- 前端 `signalScore` 保留 `null` 并显示「数据不足」，不再 `?? 0`。
- 回归：`tests/test_market_review_degraded.py`（6 项）。

### 3. 空 body 触发完整四榜 + 多轮 LLM（中高）

**现象**：`POST /api/v2/hot-analysis/run` 传 `{}` 时，所有字段套默认值
（`hot_list_n=200`、`rounds=3`），然后真的开始抓四榜并跑多轮 LLM，15s 仍未返回。

**影响**：一次误调用就消耗数分钟上游配额与 LLM 额度，调用方也收不到「你没传参数」的反馈。

**修复**：新增 `_require_run_intent()`，要求显式 `hot_list_n` / `rounds` / 非空
`stock_list` 之一，否则 **400**（在校验前、任何网络工作之前）。同步与异步两个 run 端点都已接入。
前端始终显式发送这些字段，不受影响。
回归：`tests/test_run_request_guard.py`（6 项）。

### 4. `GET /deep-research/{code}/report` 无限流（中）

**现象**：该端点会执行**完整的**深度研究（最坏 300s LLM 调用），但既无限流也不走缓存，
任何人循环 GET 即可打满线程池与 LLM 配额。

**修复**：与 `POST /deep-research` 共用同一份限流预算（3 次/分钟/IP）。
回归：`tests/test_multiuser_read_scope.py::test_deep_research_report_endpoint_is_rate_limited`。

### 5. 未配置的可选源被记为"故障"（中）

**现象**：`FINNHUB_API_KEY` 未配置时，finnhub 的失败计数持续增长（225 次），
健康面板显示"三个源全在失败"，误导排障。

**修复**：`fetch_kline_with_fallback` 对声明了 `is_configured()` 且未配置的源直接跳过，
不计失败。注意只判断「是否配置」，不用 `is_available()`（后者含历史健康度，会变成永久熔断）。
回归：`tests/test_finnhub_adapter.py::test_unconfigured_finnhub_is_skipped_without_recording_failure`。

### 6. 历史记录中的假结论无法自愈（中）

**现象**：`market_reviews.summary` 是生成时落库的字符串。修复前生成的 5 条 degraded 记录
仍写着「弱势｜30.0/100｜上涨 0 / 下跌 0」，历史页原样渲染，假结论永久留存。

**修复**：读取侧归一化 `_normalize_stored_review()` —— 仅当该行 `breadth.total == 0` 时
改写 summary/signals 为「数据不足」；**不改库、不迁移**，有真实数据的历史行原样返回。
列表与单日详情两个入口都已接入。
回归：`tests/test_market_review_history_normalize.py`（5 项）。

### 7. 对比页缺空态（低）

历史记录为 0 时，两个下拉框为空且无任何说明。已补提示：
「还没有可对比的分析记录。请先在…跑一次分析」。

## 顺带修正的测试契约

`tests/test_hot_analysis.py` 的三处 fixture 用的是不含 `total` / `available` 的旧
breadth/signals 结构；随 signals 契约升级同步更新（不是放宽断言，而是补上新契约要求的字段）。

## 未验证 / 已知边界

- **Finnhub 真实取数仍未验证**：本机无 `FINNHUB_API_KEY`。验证覆盖「未配置时跳过」与
  「响应解析（桩数据）」。配置真实 key 后可用 `GET /api/v2/data/kline?code=AAPL` 复核。
- **abandoned 上限（32）是保护而非缺陷**：它防止上游整体挂起时耗尽 fd。本轮只让原因可见，
  没有提高上限——真正的解法是减少挂起（已由既有硬超时覆盖）。
- **akshare 连续 3 天未成功**：由 baostock 兜住，属上游可用性问题，非应用缺陷。


## 附：安全审查发现的凭据泄漏路径（已修复）

自动化安全审查指出「上游异常文本进入 HTTP 响应」，核查后确认是**真实**问题，且比报告描述的更具体：

**根因**：Finnhub 的 API key 走 **query 参数**（`?token=sk-...`）。Python 的
`urllib`/`requests` 异常会把完整 prepared URL 嵌进异常消息，因此任何
`f"...{str(e)[:200]}"` 都会把 key 一起吐出去。受影响的出口有四处：
日志、`/data/health` 的 `last_error`、技术端点 `mock_reason`、以及 9 处
HTTPException 的 detail 文案。

**修复**：
- `_classify_exc()`：把异常收敛成固定枚举（`timeout` / `http_401` / `http_403` /
  `http_429` / `http_500` / `dns` / `connection` / `bad_payload` / `ceiling` / `unknown`）。
- `_redact_secrets()`：兜底清洗 `token` / `api_key` / `apikey` / `access_token` /
  `sendkey` / `key` / `secret` / `password` / `authorization` / `signature` 等参数值。
- `safe_error_text()`：端点统一的对外错误摘要，只回类别。
- 端点层 9 处 `str(e)[:200]` 全部替换；`record_failure` / `_record_source_error`
  落库前强制脱敏；适配器内部日志同样只记类别。

**为什么没有按建议"把 mock_reason 收进管理员接口"**：`mock_reason` 现在只含
`源: 类别`（例如 `akshare: timeout`），不含 URL、主机名或凭据，对普通用户
是有用的排障信息（"为什么看到的是合成数据"）。把它藏起来只会让人重新回到
"显示沙箱环境但不知道为什么"的老问题。真正敏感的细节留在服务端日志。

**测试**：`tests/test_error_redaction.py`（17 项），含端到端「带凭据的异常
经完整 fetch 链路后，reason 中不出现凭据」。

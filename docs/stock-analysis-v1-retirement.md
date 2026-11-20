# stock_analysis/v1 退役记录

> 日期：2026-11-14
> 结论：`stock_analysis/v1` 的全部功能已并入本项目，目录已从仓库移除。

`stock_analysis/v1` 是一个独立开发的「个股 K 线 + 波峰波谷 + AI 解读」小工具（FastAPI + React，端口 8100），
在仓库 `Initial commit` 时被一并提交。它长期与本项目并存于同一仓库，但没有被任何活代码引用。

## 功能对照与去向

| v1 能力 | 现在的实现 | 验证方式 |
| --- | --- | --- |
| 波峰波谷分析 | `POST /api/v2/technical/peak-trough` | 同一份 260 根 K 线跑两边，0 处字段差异、19 段 vs 19 段 |
| MACD / BOLL / KDJ | `GET /api/v2/technical/indicators` | 逐点比对，三条序列均 0 差异、最大绝对误差 0.0 |
| AI 解读（CC switch） | `POST /api/v2/technical/llm-insight` | 改用 `update_version` 的 llm_router，支持多渠道路由 |
| K 线图 + 极值标记 | `TechnicalAnalysisView.vue` | 真实 UI 渲染验证 |
| 多周期（日/周/月） | `VALID_PERIODS` | 页签切换验证 |
| CSV / JSON 导出 | 技术页导出按钮 | UI 验证 |
| 自选股 | 「⭐ 自选」页签（`WatchlistView.vue`） | UI 验证 |
| **股票搜索（代码前缀 / 名称）** | `GET /api/v2/technical/search` | 见下 |
| **Finnhub 美股日 K** | `core/data_source.py::FinnhubAdapter` | 见下 |
| AlphaVantage 美股源 | 主项目 `data_provider/alphavantage_fetcher.py` | 既有能力 |
| 限流 | `core/ratelimit.py`（滑动窗口） | 既有能力 |
| 安全头 | `core/security_headers.py` | 既有能力 |
| 输入校验 | 各端点 `Query(ge/le)` + `_coerce_*` | 既有能力 |
| admin 鉴权 | 多用户会话（比 v1 的单一 Bearer key 更强） | 既有能力 |
| 慢请求监控 | `RequestIDMiddleware`（>1s 或非 2xx 记录） | 既有能力 |
| TTL 缓存 | `core/data_source.py` 的 60s TTL + LRU | 既有能力（v1 那份是模块私有实现） |

## 本次为退役而补的两项

这两项在仓库内**没有等价物**，退役前必须补：

### 1. Finnhub 美股日 K

- 位置：`update_version/backend/core/data_source.py` 的 `FinnhubAdapter`
- 行为：读取 `FINNHUB_API_KEY`；未配置时自我禁用；只处理美股、只处理日线；
  失败返回空并由链继续，绝不抛出。
- 与原有链的关系：A 股仍是 `akshare → baostock`；美股单独走 `finnhub`。
  美股取不到数据时返回空，**不会**退化成 A 股形态的合成 mock。
- 测试：`tests/test_finnhub_adapter.py`（10 项）

### 2. 股票搜索

- 位置：`GET /api/v2/technical/search?q=`
- 行为：代码前缀（`6005`）、中文名（`茅台`）、拼音均可；上限 20 条。
- 实现：复用主项目 `src.services.name_to_code_resolver`（全量 A 股 + 港美 + 拼音模糊），
  而不是照抄 v1 的 ~100 行内置名称表；代码前缀匹配直接读其 `stockDB`。
- 前端：技术页输入框改为可搜索联想（`NAutoComplete`，300ms 防抖）。
- 测试：`tests/test_technical_search.py`（9 项）

## 未验证项

- **Finnhub 真实取数未验证**：本机未配置 `FINNHUB_API_KEY`，只验证了「未配置时自动跳过」
  与「有 key 时的响应解析（用桩数据）」。配置真实 key 后可 `GET /api/v2/data/kline?code=AAPL` 复核。

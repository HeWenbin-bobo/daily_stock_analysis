# 文档中心

这里是项目文档入口。README 负责项目概览和快速开始；更完整的配置、部署、功能说明和排障内容从这里进入。

## 按场景选择

| 我想要 | 先看 | 继续看 |
| --- | --- | --- |
| 快速了解项目能做什么 | [README](../README.md) | [完整配置与部署指南](full-guide.md) |
| 第一次把项目跑起来 | [小白客户端安装与配置](beginner-client-setup.md) | [完整配置与部署指南](full-guide.md) |
| 配置大模型渠道 | [LLM 配置指南](LLM_CONFIG_GUIDE.md) | [LLM 服务商配置指南](llm-providers.md)（含 xAI Grok 直连） |
| 配置推送通知 | [通知能力基线](notifications.md) | [完整配置与部署指南](full-guide.md) |
| 部署到服务器或云平台 | [部署指南](DEPLOY.md) | [云端 WebUI 部署](deploy-webui-cloud.md)、[Zeabur 部署](docker/zeabur-deployment.md) |
| 使用 Bot / IM 接入 | [Bot 命令与接入](bot-command.md) | [Bot 平台配置](bot/)、[Grok Bot 集成](grok-bot-integration.md) |
| 排查运行问题 | [FAQ](FAQ.md) | [更新日志](CHANGELOG.md) |
| 处理数据源失败或降级 | [数据源稳定性与故障处理图示](data-source-stability.md) | [FAQ](FAQ.md) |
| 确认某个市场支持哪些数据 | [市场支持与边界](market-support.md) | [数据中心](data-center-diagnostics.md) |
| 参与开发或提交 PR | [贡献指南](CONTRIBUTING.md) | [API 规格](architecture/api_spec.json) |

## 快速开始

| 文档 | 内容 |
| --- | --- |
| [README](../README.md) | 项目定位、核心能力、快速开始、推送效果 |
| [小白客户端安装与配置](beginner-client-setup.md) | 面向不会代码用户的客户端下载、模型配置、新闻源配置和常见问题 |
| [完整配置与部署指南](full-guide.md) | 环境准备、运行方式、配置说明、部署路径和常见问题 |
| [FAQ](FAQ.md) | 常见配置、模型、通知、部署和运行问题 |
| [数据源稳定性与故障处理图示](data-source-stability.md) | TickPlus（A 股 / ETF 首选）、Tushare、TickFlow、AkShare、Efinance、YFinance、Longbridge 等已接入源的使用场景、fallback 链路和推荐配置 |
| [数据中心](data-center-diagnostics.md) | 只读 Provider 能力、数据集质量、精确市场支持与运行时优先级 |
| [市场支持与边界](market-support.md) | A股/港股/美股/日股/韩股/台股/澳股的可用数据、suffix 规则、降级边界与不承诺项 |
| [澳大利亚 ASX 市场支持](asx_support.md) | 澳股 `.AX` 显式代码、XASX/悉尼交易日历、Yahoo 行情与双币种财报边界 |
| [更新日志](CHANGELOG.md) | 版本变化、能力调整和迁移说明 |

## 配置

| 文档 | 内容 |
| --- | --- |
| [LLM 配置指南](LLM_CONFIG_GUIDE.md) | 大模型渠道、三层配置、Web 设置页和常见模型配置 |
| [LLM 服务商配置指南](llm-providers.md) | Provider 预设、Actions 映射、错误分类和诊断建议 |
| [原生 HTTPX 传输说明](llm-native-transport.md) | 内置零 SDK 原生多协议 HTTPX + SSE 传输、协议解析与中转站规则 |
| [LiteLLM YAML 示例](examples/litellm_config.example.yaml) | LiteLLM 多渠道配置示例 |
| [Grok Bot Skill 示例](examples/grok_bot/README.md) | 给 Grok Bot 粘贴的最小 Skill，调用现有 REST |
| [通知能力基线](notifications.md) | 企业微信、飞书、Telegram、Discord、Slack、邮件等通知渠道配置 |
| [Tushare 股票列表指南](TUSHARE_STOCK_LIST_GUIDE.md) | Tushare 股票列表相关配置和使用说明 |

## 使用专题

| 文档 | 内容 |
| --- | --- |
| [自选股变化状态与下一步](watchlist-next-action.md) | 首页自选股列表的变化、状态、下一步三段信号、映射规则和后续扩展边界 |
| [Bot 命令与接入](bot-command.md) | Bot 命令、Webhook、平台接入和回调说明 |
| [Bot 平台配置](bot/) | 飞书、钉钉、Discord 等 Bot 配置截图和补充说明 |
| [实时告警中心](alerts.md) | EventMonitor 基线、Web 规则管理、通知结果、冷却状态和 Phase 边界 |
| [个股研究聚合 API](stock-profile-api.md) | 单一 stock-profile 契约、分块质量状态、代码归一与后续 Web 边界 |
| [DecisionSignal 决策信号专题](decision-signals.md) | AI 建议池字段语义、API、Web 展示、告警/通知/组合风险联动、后验评估、脱敏、迁移与回滚 |
| [ETF 轮动](etf-rotation.md) | `--etf-rotation` 规则化双动量轮动：规则、配置、报告章节、参数平原解读与数据告警边界 |
| [ResearchArtifact 结构化研究产物](research-artifact.md) | structured_report 字段、Thesis / Evidence / Invalidation / Next Action / Data Quality 契约和旧报告兼容边界 |
| [组合风险与暴露看板](portfolio-risk-exposure-dashboard.md) | 持仓页风险旗标、市场暴露、币种暴露和价格质量聚合展示 |
| [选股解释契约](screening-explanations.md) | Why Selected / Why Now 的后端确定性解释、来源、质量状态与缺失值边界 |
| [资讯 / 情报源](intelligence-sources.md) | RSS/Atom 合规资讯源配置、测试、拉取、去重、存储、查询与安全边界 |
| [分析上下文包契约、运行态消费与可见性](analysis-context-pack.md) | AnalysisContextPack 首版范围、字段质量状态、P1/P2 内部契约、P3 Prompt 摘要消费、P4 历史/API/Web 低敏可见性、P5 数据质量评分、P6 迁移回滚与源码锚点；完整指南补充 #1386 阶段感知分析、迁移与回滚入口 |
| [图片识别 Prompt](image-extract-prompt.md) | 图片识别股票信息的 Prompt 与使用边界 |
| [OpenClaw Skill 集成](openclaw-skill-integration.md) | OpenClaw / Skill 外部集成说明 |
| [Grok Bot 集成](grok-bot-integration.md) | 2026-08-11 Grok Bot（AI teammate）与 DSA REST / DecisionSignal / Skill 的对接边界 |

## 部署与打包

| 文档 | 内容 |
| --- | --- |
| [部署指南](DEPLOY.md) | 服务器部署、Docker、systemd、Supervisor 等部署方式 |
| [项目进度：扩展应用完整测试 + Docker 部署 + 缺陷修复 2026-11-22](progress/project-progress-2026-11-22.md) | 两轮审查（code-reviewer + security-reviewer）修复 11 项：PDF IDOR（含默认分支）、ema-vs-ma 永不触发、sharpe=0 判最差、hyperopt fd 泄漏、年化含预热段、脏价格归零持仓、portfolio None price、超时形同虚设、watchlist 丢 user_id、fail-open 回落；1131 + 8507 测试通过、Docker healthy E2E、文件整理清单与回滚方式 |
| [项目进度：融合上游 v3.37.0（2026-12-21）](progress/project-progress-2026-12-21.md) | 合并 upstream/main 215 提交（ef44660f→793ab637）：42 个冲突解决（LiteLLM 移除/多用户认证保留/AGENTS.md 重构/api_spec 重生成/CI 上游结构/前端多用户登录）；11081 后端 + 1883 前端 + 1131 扩展测试；文件整理（进度文档归档 docs/progress/、清理 11MB 探针日志） |
| [项目进度：多用户登录 + Docker 部署 + 安全加固收官 2026-11-20](progress/project-progress-2026-11-20.md) | 上游同步 29 提交、多用户认证、SSRF 加固、用户隔离、5-20 轮探索修复；1131 测试通过、46 条 CHANGELOG；含验证情况、未验证项、风险点与回滚方式 |
| [多用户登录与 Docker 部署进展](progress/multiuser-docker-progress.md) | 本次改造的范围、验收证据、已知边界与回滚方式 |
| [用户系统升级研究](progress/user-system-upgrade-research.md) | 现状盘点（账号/会话/拦截/数据归属）、12 项问题（旧凭据迁移死路、bootstrap 顺序、主应用无数据归属等）、分阶段升级路线与待决策项 |
| [项目进度：用户系统升级（真多租户）+ 扩展应用 Docker 探索 2026-12-22](progress/project-progress-2026-12-22.md) | 认证层治理（Argon2id/8 位/审计/会话 GC/只读认证卷）+ 主应用真多租户（7 表 user_id + watchlist_items + 全接口按会话过滤）+ 扩展端 Docker 探索 14 项修复；扩展 1136 + 主应用定向 410/240/71 测试通过、双镜像 healthy、agent-browser 全页签 |
| [项目进度：扩展应用安全加固与隔离收尾 2026-11-19](progress/project-progress-2026-11-19.md) | 第 17-20 轮探索：14 项修复（用户隔离收尾 8、SSRF 三层缺口 2、输入护栏 2、资源/审计 2），1131 测试通过、容器/宿主 md5 DIFF=0、容器内跨用户 E2E 验证；含已知边界与回滚方式 |
| [stock_analysis/v1 退役记录](progress/stock-analysis-v1-retirement.md) | 旧独立工具的功能去向对照表，以及为退役补齐的 Finnhub 与股票搜索 |
| [探索模式第 5 轮修复记录](progress/exploration-round5-extended.md) | 降级不可诊断、无数据假结论、空 body 触发重活等缺陷的修复与验证 |
| [探索模式第 6 轮交付验收](progress/exploration-round6-delivery.md) | 人机校验可绕过、健康面板配置态、自选股校验、UI 残留旧数据等缺陷；第 7-8 轮补「监控中心」页签（告警/渠道/审计/用量/热榜）并修四个删除入口恒 403、mock 名称泄漏、限流不认 `TRUST_X_FORWARDED_FOR`；第 9-16 轮修验证码 PNG 化、webhook/SMTP SSRF、历史库四表用户隔离、market-data 批量缓存、审计越权、日期校验；第 17 轮收尾写/删/触发端点归属校验（compare/history/scheduled-tasks/cron-trigger + save_analysis_run 写入丢归属）+ LLM 端点限流；第 18 轮统一 '' 桶语义、修 LLM base_url SSRF 严重缺口（含粒度精修放行本地代理）、转账归属 fail-open、rebalance/llm_usage 横向越权读；第 19 轮补分析任务 status/cancel/stream 归属校验（task_id→owner 映射 + TTL/容量上限）；第 20 轮修应用关闭不清理后台落库任务、deep-research 审计身份可伪造；含 Docker 重建容器的坑、一次修复引入的安全回归、以及 docker cp 逐文件部署的漂移教训 |
| [云端 WebUI 部署](deploy-webui-cloud.md) | 云服务器访问 WebUI 的部署说明 |
| [Zeabur 部署](docker/zeabur-deployment.md) | Zeabur 平台部署说明 |
| [桌面端打包说明](desktop-package.md) | Electron 桌面端和 Web 构建产物打包说明 |

## 参考与开发

| 文档 | 内容 |
| --- | --- |
| [API 规格](architecture/api_spec.json) | FastAPI OpenAPI 规格产物 |
| [贡献指南](CONTRIBUTING.md) | Issue、PR、测试、文档同步和协作要求 |

## 多语言

| 文档 | 内容 |
| --- | --- |
| [英文文档索引](INDEX_EN.md) | English documentation index |
| [英文 README](README_EN.md) | English project overview and quick start |
| [繁中 README](README_CHT.md) | 繁體中文項目概覽與快速開始 |

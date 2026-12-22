# AGENTS.md

本文件是本仓库 AI 协作规则的唯一真源，目标是减少返工并保持改动与项目契约一致。如本文件与可执行代码/脚本/工作流不一致，以实际可执行内容为准，并在相关改动中顺手修正文档。

## 0. 产品演进原则（做减法，重核心价值）

- **做减法优先于做加法**：产品主链路已完整，后续迭代以**收敛、精简、做深核心体验**为主，避免堆砌边角料功能、平行入口、重复模板或低频兼容开关。
- **聚焦必要且高价值的改动**：新增能力须有清晰的用户价值；能通过复用或精简现有能力解决的，默认不新增开关、入口或独立模板。
- **把核心功能做简单、做可靠**：优先提升分析质量、数据与调度稳定性、交互简洁度及排障效率；每新增一个配置项、CLI 参数、页面入口或文档文件，都应审视是否真有必要、能否删旧替新。
- **取舍边界（防止矫枉过正）**：需求规划、Issue 评估与 PR 审查（`analyze-issue` / `analyze-pr`）须附带「必要性与减法评估」，但该评估属于**产品取舍建议（由维护者决策）**，**不作为 AI 自动评审的硬性合入阻断条件**（硬阻断仍以 §7 列表为准）；正常的 Bug 修复、稳定性提升、文档纠偏及清晰低耦合的实用改进不应被机械拦截。

## 1. 硬规则

- 遵循目录边界：后端 `src/`、`data_provider/`、`api/`、`bot/`；Web `apps/dsa-web/`；桌面端 `apps/dsa-desktop/`；部署与流水线 `scripts/`、`.github/workflows/`、`docker/`。
- 未经明确确认，不执行 `git commit`、`git tag`、`git push`；commit message 使用英文，不添加 `Co-Authored-By`。
- 不写死密钥、账号、路径、模型名、端口或环境差异逻辑；优先复用现有模块、配置入口、脚本和测试，不新增平行实现。
- 默认稳定性优先，克制与当前任务无关的重构；禁止在仓库工作树内创建 `git worktree`（临时 worktree 放仓库外目录）。
- 新增或变更配置项/环境变量时，必须同步 `.env.example` 与相关文档，并评估本地、Docker、GitHub Actions、API、Web、Desktop 影响。
- 涉及用户可见能力、CLI/API 行为、部署方式、通知方式、报告结构变化时，必须同步更新相关 `docs/*.md`（`docs/CHANGELOG.md` 由发版流程汇总归档，常规 PR 无需手写）。
  - `README.md` 仅承载首页级信息（定位、核心能力总览、快速开始、主要入口、赞助/合作），细则写入 `docs/*.md`。
  - 修改中英双语文档之一时，评估另一份是否同步；未同步须在交付说明中写明原因。
- 修改报告格式、报告渲染或 Web UI 界面时，PR 描述须附受影响报告/页面截图（涉及前后差异优先附前后对比），无法截图时写明原因与可复现替代证据；一次性验收截图不得作为仓库文件合入。
- 运行日志（`logger.*` / `logging.*`）统一使用简洁英文（由 `scripts/check_english_logs.py` 校验）；用户可见分析报告、推送通知、机器人回复与 Web UI 继续保留多语言配置（如 `REPORT_LANGUAGE`）；注释与 docstring 以清晰准确为准，与文件语境保持一致。

- 改写性操作：`git reset`、`git rebase`、强制推送、删除历史等，必须用户明确指示后才可执行。
- **禁止写入上游仓库**：`upstream` remote 指向原始项目，只用于 `fetch` 同步；任何写入上游的操作——`git push upstream ...`、针对上游的 `gh pr` / `gh issue` / 评论等写操作——一律不执行。推送只允许发往 `origin`（本 fork）。本机已将 `upstream` 的 push URL 设为 `DISABLE`（`git remote set-url --push upstream DISABLE`）以从配置层面根除误推，不要恢复它。
- **密钥/凭据绝不入库、绝不打印**：任何 API Key、token、密码不得进入 commit/push 或日志输出；提交前必查 `git status` 与 `git diff --cached`，含密钥的配置文件、日志、截图、临时文件一律排除。密钥只存在于本机 `.env`（不入库）或运行时环境变量。
- **大文件红线**：任何大于 95MB 的文件不得 commit（GitHub 硬限制单文件 100MB）。安装包、模型权重、构建产物（`dist/`、`node_modules/`）不入库。
- **瞬态状态不入库**：工作区常驻的未跟踪杂物——`.omc/`、E2E 截图（如 `e2e_*.png`）、探针/取证脚本与输出、`__pycache__/`、`update_version*/backend/data/*.db` 等运行时数据——一律勿提交；`git add -A` 后必须抽查 `git status --short` 确认它们未被暂存。
- commit message 标题使用英文，用 `feat:/fix:/chore:/docs:/test:` 等常规前缀；正文（如有）分块说明用户可感知的变化，不写“修复若干问题”这类模糊表述。
- **commit 内容必须详细写清楚**：每个 commit 的正文必须分块写明「改了什么（文件/符号级）、为什么这么改、行为变化、影响面、验证情况与未验证项」；禁止只有一行标题的空正文提交（`--allow-empty-message`/纯标题提交），禁止用“更新若干文件”“修复若干问题”这类模糊描述代替具体说明。合并 commit 须列出上游提交范围、冲突文件及各自取舍、测试适配与验证结果。
- `docs/CHANGELOG.md` 的 `[Unreleased]` 段使用**扁平格式**：每条独立一行，格式为 `- [类型] 描述`，类型取值：`新功能`/`改进`/`修复`/`文档`/`测试`/`chore`；**禁止在 `[Unreleased]` 内新增 `### 类目标题`**，以减少并发 PR 的 merge 冲突。发版时由 maintainer 汇总整理成带标题的正式格式。
- 用户可见的 UI 文案、错误提示一律使用中文。
- 引用实测数据时注明样本量与条件（如“40 次冷连接实测 p95≈6.4s”），不脱离语境引用数字。
- 不删/不覆盖 `docs/` 与历史分析记录；发现历史数字与现状不符时先查 git 历史再下结论，不凭当前代码臆断历史行为。
- 不擅自修改 `AGENTS.md` / `CLAUDE.md` 本身：改动由 AI 提出草案、用户确认后落地。
- **督促任务**：用户下达督促任务后，每次回答末尾都要提醒该任务尚未完成，直到用户明确解除。

### 1.1 PR 标题规范（非阻断建议）

- 推荐 `<类型>: <修改内容>`（`fix`/`feat`/`refactor`/`docs`/`chore`/`test`/`ci`），不添加 `[codex]`、`codex`、`autocode`、`copilot` 等工具前缀；仅作协作提示，不作为合入阻断项。

### 1.2 贡献质量底线与 Review 反馈收敛

- 贡献质量以解决明确问题、最小化影响面、保持契约一致、覆盖真实风险路径为准，不接受堆叠补丁、broad fallback/静默降级、或 mock 掉真实风险层的测试。
- **真人核验底线（轻量化不折腾贡献者）**：欢迎 AI 辅助开发，但所有 PR 须由真人逐行读懂 diff 并核验关键行为（详见 `docs/CONTRIBUTING.md`、`docs/CONTRIBUTING_EN.md` 与 `.github/PULL_REQUEST_TEMPLATE.md`）；未经真人审查的纯 AI 自动 PR、无人值守批量扫 Issue PR、第三方商业推广 PR 或缺少真实样本的外部格式大 PR 可直接关闭，且不新增机械化 PR 正文格式阻断检查折腾正常贡献者。
- 收到 review 反馈后，禁止只在评论行打局部 patch：须逐条列出原问题与根因，排查同一业务语义涉及的全部入口（runtime、API/Web、CLI、docs、workflow、tests），修复完整契约并补回归测试，同时保持 PR 描述与实际 diff 一致。CI 通过不能替代人工语义收敛。

## 2. AI 协作资产治理

- 规则真源：根目录 `AGENTS.md`。
- Claude 兼容入口：根目录 `CLAUDE.md`（指向 `AGENTS.md` 的软链接）与 `.claude/skills`（包含与 `.agents/skills/` 同步的兼容副本；支持软链接的平台也可使用指向 `../.agents/skills` 的软链接）。Windows 使用 `core.symlinks=false` 时直接读取 `.claude/skills/` 副本，不依赖创建软链接。
- 仓库协作 skill 真源：`.agents/skills/`（含 `analyze-pr`、`analyze-issue`、`fix-issue`，须带 YAML frontmatter 并引用 `AGENTS.md`）。
- Copilot 入口：`.github/copilot-instructions.md` 与 `.github/instructions/*.instructions.md`；如与本文件冲突，以 `AGENTS.md` 为准。
- 本地审查/分析产物：**默认直接输出在对话中，不落盘**；仅当用户明确要求存档时写入 `.reviews/`（已加入 `.gitignore`）。
- 根目录 `SKILL.md` 与 `docs/openclaw-skill-integration.md` 属于产品外部集成说明，不是仓库协作治理真源。
- 修改 AI 协作治理资产后，必须执行：`python scripts/check_ai_assets.py`。

## 3. 仓库速览与常用命令

- 定位：覆盖 A 股、港股、美股、日股、韩股、台股的股票智能分析系统（抓取数据 -> 技术/新闻分析 -> LLM 分析 -> 报告 -> 推送）。
- 入口：`main.py`（分析/CLI）、`server.py`（FastAPI）、`apps/dsa-web/`（Web）、`apps/dsa-desktop/`（Electron）。
- 扩展应用：`update_version/`（独立 FastAPI :8002 + 独立前端 + 独立镜像/容器）；复用主项目 `src/ api/ data_provider/ bot/ strategies/`，读主应用认证卷、写自己的业务库。

```bash
# 运行
python main.py [--debug | --dry-run | --stocks 600519,hk00700,AAPL | --market-review | --schedule | --serve | --serve-only | --doctor]
uvicorn server:app --reload --host 0.0.0.0 --port 8000

# 验证（Windows 运行 ci_gate.sh 需 Git Bash / WSL）
./scripts/ci_gate.sh
python -m pytest -m "not network"
python -m py_compile <changed_python_files>
cd apps/dsa-web && npm ci && npm run lint && npm run build
cd apps/dsa-desktop && npm install && npm run build
python scripts/check_ai_assets.py
```

### update_version 扩展应用

```bash
# 后端测试必须在**仓库根**执行 —— conftest 靠相对导入 `from src import auth`
# 解析主项目包，在 update_version/backend 目录内执行会 ModuleNotFoundError。
python -m pytest update_version/backend/tests/ -q

# 前端（构建产物 dist/ 已入库，改源码后必须重建并提交）
cd update_version/frontend && npm run build

# 本地 Docker（compose 路径，需根 .env 里的 key）
docker compose -f ./update_version/docker-compose.yml up -d --build
curl -s http://localhost:8002/ready
```

## 4. 默认工作流

1. 判断任务类型与改动边界（后端 / API / Web / Desktop / Workflow / Docs / AI 治理），识别高风险区域（配置语义、API/Schema、数据源 fallback、报告结构、认证、调度、发布、桌面启动链路）。
2. 先读现有实现、配置、测试、工作流与文档，再做最小改动；文档与实际代码冲突时优先信可执行代码。
3. 按 §5 验证矩阵检查，并按 §8 交付结构输出结果。

## 5. 验证矩阵

| CI 作业名 | 来源 | 说明 | 阻断 |
| --- | --- | --- | --- |
| `🔎 Change Detection` | `.github/workflows/ci.yml` | 路径变更检测 | 是 |
| `ai-governance` | `.github/workflows/ci.yml` | `python scripts/check_ai_assets.py` | 是 |
| `backend-tests (1/3)`..`(3/3)` | `.github/workflows/ci.yml` | 语法、flake8、确定性检查与 3 分片离线 pytest | 是（触发时） |
| `docs-contract-tests` | `.github/workflows/ci.yml` | PR 仅改文档/fixture 契约资产时运行引用 docs/fixtures 的测试文件（替代三分片后端全量） | 是（触发时） |
| `backend-gate` | `.github/workflows/ci.yml` | 汇总前置、后端分片与文档契约测试门禁 | 是 |
| `docker-build` | `.github/workflows/ci.yml` | Docker 构建与关键模块导入 smoke | 是（触发时） |
| `docker-build-update-version` | `.github/workflows/ci.yml` | update_version 独立镜像构建与运行期路径/健康/SIGTERM 验证 | 是（触发时） |
| `web-gate` | `.github/workflows/ci.yml` | `npm run lint` + `npm test` (Vitest) + `npm run build` + Playwright smoke（含浏览器缓存） | 是（触发时） |
| `desktop-tests` | `.github/workflows/ci.yml` | `apps/dsa-desktop` 单元测试（`npm test`） | 是（触发时） |
| `site-gate` | `.github/workflows/ci.yml` | `apps/dsa-site` 文档站构建与契约测试 | 是（触发时） |
| `desktop-futu-package-windows` / `desktop-futu-package-macos` | `.github/workflows/ci.yml` | 桌面端 Futu 打包验证 | 是（触发时） |
| `ci-gate` | `.github/workflows/ci.yml` | 统一汇聚 PR / `merge_group` / `main` 全链路门禁结果 | 是 |
| `release` | `.github/workflows/release.yml` | 统一原子发布编排（前置 Gate -> 原生 amd64/arm64 Docker 合并 manifest 与溯源 -> Windows/macOS 打包 -> Release） | tag/手动 |
| `network-smoke` | `.github/workflows/network-smoke.yml` | `pytest -m network` + `scripts/test.sh quick` | 否 |
| `pr-review` | `.github/workflows/pr-review.yml` | 手动触发的只读静态检查 + AI 审查 | 否 |

按改动面执行本地检查：
- Python 后端：优先 `./scripts/ci_gate.sh`，最低 `python -m py_compile` + 最近确定性测试。
- Web / Desktop：Web 执行 `npm run lint && npm run build`；Desktop 先构建 Web 再构建 Electron，受平台限制未验证项须明确写出。
- API / Schema / 认证：后端验证 + 受影响客户端构建，并明确写出字段/会话兼容性影响。
- AI 治理与文档：治理资产改动须跑 `python scripts/check_ai_assets.py`；纯文档改动需核对命令与文件名与仓库一致。
- 网络或三方依赖：先跑离线/确定性检查，确认 timeout、retry、fallback 与降级路径，未做在线验证须说明原因。

### 按改动面执行（补充）

- Python 后端改动：
  - 适用范围：`main.py`、`src/`、`data_provider/`、`api/`、`bot/`、`tests/`
  - 优先执行：`./scripts/ci_gate.sh`
  - 最低要求：`python -m py_compile <changed_python_files>`
  - 若影响 API、任务编排、报告生成、通知发送、数据源 fallback、认证、调度，交付说明中要写明是否覆盖了对应路径。

- Web 前端改动：
  - 适用范围：`apps/dsa-web/`
  - 默认执行：`cd apps/dsa-web && npm ci && npm run lint && npm run build`
  - 若涉及 API 联调、路由、状态管理、Markdown/图表渲染或认证状态，交付说明中要明确说明联动面和未覆盖风险。

- 桌面端改动：
  - 适用范围：`apps/dsa-desktop/`、`scripts/run-desktop.ps1`、`scripts/build-desktop*.ps1`、`scripts/build-*.sh`、`docs/desktop-package.md`
  - 默认执行：先构建 Web，再构建桌面端
  - 如受平台限制未能完整验证，需要明确说明是否验证了 Web 构建产物、Electron 构建以及 Release 工作流影响。

- update_version 扩展改动：
  - 适用范围：`update_version/backend/**`、`update_version/frontend/**`、`update_version/Dockerfile`、`update_version/docker-compose.yml`
  - 后端：在**仓库根**执行 `python -m pytest update_version/backend/tests/ -q`（在子目录内跑会因主项目 `src` 包解析失败而收集报错）
  - 前端：`cd update_version/frontend && npm run build`（`vue-tsc --noEmit` 含在 build 里）；`dist/` 入库，改源码必须重建并提交
  - Docker：改动 Dockerfile / compose / entrypoint 时，实际构建一次镜像并验证容器 `healthy` + `/ready` 返回 `db=ok, cron=ok`
  - 改了后端接口后，用真实容器 curl 一遍受影响端点（`/api/v2/*`），只跑 pytest 覆盖不到容器内的路径/挂载/权限问题

- API / Schema / 认证联动改动：
  - 适用范围：`api/**`、`src/schemas/**`、`src/services/**`、`apps/dsa-web/**`、`apps/dsa-desktop/**`
  - 至少覆盖对应后端验证 + 受影响客户端构建验证。
  - 若涉及登录、Cookie、会话、轮询状态、字段增删或枚举变化，必须明确写出兼容性影响。

- 文档与治理文件改动：
  - 适用范围：`README.md`、`docs/**`、`AGENTS.md`、`.github/copilot-instructions.md`、`.github/instructions/**`、`.agents/skills/**`、`.claude/skills/**`
  - 不强制代码测试。
  - 需确认命令、配置项、文件名、工作流名称与实际仓库一致。
  - 改动 AI 协作治理资产时，执行 `python scripts/check_ai_assets.py`。

- 工作流 / 脚本 / Docker 改动：
  - 适用范围：`.github/**`、`scripts/**`、`docker/**`
  - 运行最接近改动面的本地验证。
  - 交付时说明影响了哪条流水线、发布路径或部署路径。
  - 若未执行 Docker / GitHub Actions 相关验证，明确说明原因与潜在风险。

- 网络或三方依赖相关改动：
  - 先跑离线或确定性检查。
  - 优先确认 timeout、retry、fallback、异常文案、降级路径是否仍然成立。
  - **重试语义**：查询/下载类请求可自动重试一次（冷连接尾延迟大，裸超时会间歇性失败）；**提交类 POST（下单、触发分析、创建任务）不自动重试**——无法确认服务端是否已建任务，重复提交有重复扣费/重复执行风险，失败让用户手动重试。
  - 站外服务冷连接尾延迟大，超时预算要按实测 p95 留余量（引用实测数据注明样本量与条件）。
  - 若未执行在线验证，必须明确写出原因。

## 6. 稳定性护栏

- 配置：新配置优先做到“不配置也可运行，配置后增强能力”，避免叠加互斥开关。
- 数据源与通知：单一数据源或单一通知渠道失败不应拖垮整个分析主流程（除非明确要求 fail-fast）。
- 客户端兼容：改 API / Schema / 认证 / 报告载荷时优先追加字段、保留旧字段或提供兼容层，同步评估 Web 与 Desktop。
- `EXTRACT_PROMPT`：修改 `src/services/image_stock_extractor.py` 中 `EXTRACT_PROMPT` 时，PR 描述须附完整最新 prompt。
- 发布：自动 tag 默认 opt-in（仅 commit title 含 `#patch` / `#minor` / `#major` 触发）；手动 tag 须用 annotated tag。

## 7. Issue / PR / Skill 工作流

- 仓库内置 skill：`.agents/skills/analyze-pr/SKILL.md`、`.agents/skills/analyze-issue/SKILL.md`、`.agents/skills/fix-issue/SKILL.md`；`.claude/skills/` 保留同步副本，兼容 Claude Code。
- 每次 PR 创建/更新、PR 审查或 Issue 分析前，必须先刷新基线：检查 `git status --short` 并执行 `git fetch --all --prune`；**仅当**工作区干净且当前分支可 fast-forward 时执行 `git pull --ff-only`。否则不得强行切分支、stash、reset 或覆盖本地状态，改用已 fetch 的远端 refs/PR head 分析并记录本地 HEAD 与远端基线。
- 除上述安全 fast-forward 同步外，不得未经确认执行 `git pull`、`git push`、`git tag`、`gh pr create/merge/close`。
- PR 审查遵循 `.agents/skills/analyze-pr/SKILL.md`（文件覆盖账本 + 14 维影响面清单 + 因果链 + 描述与 diff 核对）。
- **合入阻断条件**（仅限以下情形；§0 的产品减法/必要性评估属于维护者取舍建议，不单独作为硬阻断）：
  - 正确性或安全性问题
  - 阻断型 CI 未通过
  - PR 描述与实际 diff 存在实质性矛盾
  - 存在不可逆变更（持久化/配置自动改写/外部状态写入/发布策略）但未说明恢复路径
  - 反复出现未收敛的契约漂移、补丁堆叠或验证证据失真

## 8. 默认交付结构

交付结果直接聚焦事实与影响，禁止空泛套话：
- `改了什么`（新增文件 vs 修改的既有运行时文件，带 `path:line`）
- `行为变化`（改前 vs 改后，谁会感知）
- `影响面`（是否涉及配置/环境变量、API/CLI、UI/Web/Desktop、报告/通知、CI/Docker）
- `验证情况与未验证项`
- `不可逆变更`（仅在存在持久化/配置迁移/外部状态写入时展开恢复路径；否则写“无”）

## 8.1 Review 反馈处理与补丁堆叠禁止

当你处理 review 反馈时，禁止只在 reviewer 点名的位置追加局部 patch 后声称“已全部修复”。你必须先重新理解 reviewer 指出的业务契约，再检查同一语义涉及的所有入口、配置、测试、文档、workflow 和用户可见路径。

收到 review 反馈后，必须按以下顺序处理：

1. 逐条列出 reviewer 指出的原问题。
2. 说明根因，不能只描述“改了哪几行”。
3. 找出同一语义影响的所有相关路径，例如 runtime、API/Web、CLI、diagnostics、workflow、docs、tests。
4. 修复完整契约，而不是只修复当前失败测试或当前评论行。
5. 补充能覆盖 reviewer 反例的回归测试、最终入口验证，或明确说明无法验证的原因。
6. 同步更新 PR body，保证 scope、验证结果、兼容性、风险和回滚方案与当前 head 一致。

如果你无法完成上述收敛，不要继续堆叠补丁，不要声称 ready for merge。应主动说明当前 PR 需要拆分、关闭重做，或请求维护者确认新的最小范围。

以下行为会被视为低质量 PR：

- 用 broad fallback、静默降级、`return False/None/[]` 掩盖不清晰的契约。
- 测试 mock 掉真实风险层，只证明局部实现通过。
- CI 通过后声称问题已关闭，但没有覆盖 reviewer 指出的反例。
- PR body 与实际 diff、验证结果或兼容风险不一致。
- review 后继续追加零散 patch，而不是重新收敛完整语义。
- 同一业务语义在 runtime、Web/API、docs、workflow、tests 中表现不一致。

CI 通过只能说明自动检查通过，不能替代人工语义收敛，也不能单独证明 reviewer 指出的反例已经关闭。

## 9. 交付与发布

- 默认交付结构：
  - `改了什么`
  - `为什么这么改`
  - `验证情况`
  - `未验证项`
  - `风险点`
  - `回滚方式`
- 如果是 `docs` 任务，可直接写：`Docs only, tests not run`，但仍需说明是否核对了命令和文件名。
- 自动 tag 默认不触发，只有 commit title 包含 `#patch`、`#minor`、`#major` 才会触发版本号更新。
- 手动打 tag 必须使用 annotated tag。
- 用户可见变更优先通过 PR 合入，并补齐 label 与验证说明。

## 10. 长会话工作纪律

- **写大文件前先在脑中过一遍完整内容再落笔**；输出出现乱码、重复、外语混杂等损坏迹象时，立即停止输出，用 `git checkout -- <file>` 恢复，改用小块 Edit 逐段应用。
- 每次 Write/Edit 大文件后用 `git diff` 人工核对再提交；损坏内容绝不进入 commit。
- 长会话（>300k tokens）写大文件易损坏，小块 Edit 更可靠。
- **给端点加横切逻辑（限流/日志/审计）后，先查直调该端点的测试**：用 `SimpleNamespace` 构造假 request 直接调端点函数的测试，只带了端点当时用到的 request 字段；新增任何读 `request.client`/`request.headers`/`request.url` 的逻辑都会让它们 `AttributeError`。修法是给测试补字段 + 用 `monkeypatch` 打桩横切逻辑（测试验证的是业务语义，限流等横切是无关关注点），**不要为通过测试去削生产护栏**。

## 11. 调试与验证纪律

- **派生值不持久化**：凡是能从其它配置推导出来的东西（如由 base_url 推导的端点路径），运行时推导，绝不入库或写入设置文件——持久化的派生值会在用户改上游配置后变成脏状态。
- **失败必须可见**：任何异步/流式操作（LLM 对话、分析任务、数据抓取）失败时，错误必须写入日志且对用户可见（API 错误响应 / UI 错误提示）；不允许"请求失败但界面只是空白"或静默吞错。
- **改完 UI 必须冒烟看真实渲染**：样式继承、文字可见性、布局溢出等问题靠读代码发现不了，须截图 + 视觉检查确认（自动化用 agent-browser 等工具模拟真实操作）。
- **无内部超时的外部调用必须加硬超时**：上游接口挂起会拖垮整个 fallback 链（实测 akshare 行情接口挂起 197s）。硬超时用 daemon 线程 + `join(timeout)` 模式；`ThreadPoolExecutor` 的 `with` 块退出会调 `shutdown(wait=True)` join 挂起线程，超时形同虚设——超时路径必须显式 `create` + `shutdown(wait=False)`。代价是超时后工作线程继续跑到自然结束（有界泄漏），高并发入口应再加信号量限流。
- 用户报"无响应/空结果"时先复现服务端真实请求，再查前端显示链路——两边都可能吞错误。
- **多用户鉴权：会话是唯一身份来源**。启用认证后，`request.state.current_user` 由可撤销会话解析而来，`X-User-Id`、payload 的 `user_id`、前端存的 `userId` 都只是「申请人」，不能作为身份。写接口一律 `_owner_scope_user_id()`，读接口一律 `_read_scope_user_id()`；显式声明他人身份返回 403（超管可跨用户），不得静默改写成自己、也不得静默放行。
- **列表接口的默认值就是全部数据**：分页/过滤参数缺省时最容易泄露他人数据。新增读接口时先问「不传过滤条件会返回谁的记录」，并在会话态强制收窄。
- **超管读视图与主应用语义一致**：主应用 `read_scope_user_id` 对超管返回 `None`（不过滤、可跨用户）；扩展端 `_read_scope_user_id` 也必须对超管默认返回 `None`（未声明 `user_id` 时），不要回落到超管自身 id——否则超管审计时只能看到自己，和主应用相反。
- **全局共享资源的写/管理操作仅超管**：大盘复盘（`market_reviews` 全局表）、`data/cache/clear`、`hyperopt/cleanup`、`cron/jobs` 这类跨用户生效的端点，在认证启用时必须加超管守卫（`_require_superadmin`），本地模式（`ADMIN_AUTH_ENABLED=false`）保持旧行为；`cron/run-log` 普通用户只看自己 job 的日志。
- **分页 offset 必须 clamp**：`(page - 1) * page_size` 在 `page` 为 10^21 级大整数时会溢出 SQLite 64 位整数（`OverflowError` → 500）。所有 repo 的 offset 统一 `min(..., 2**63 - 1)`，并在端点层或 repo 层对超大页码返回空页而不是报错。
- **聚合视图的每个块都要按 owner 收窄**：`StockProfileService` 这类把多来源拼在一起的读接口（research/portfolio/monitors 等块），只给其中一个块加 `user_id` 过滤不够——逐个块核对数据来源，`get_profile(user_id=...)` 透传到每个查询，无会话/超管不传参数以保持旧契约。
- **共享认证目录必须只读、业务库必须可写**：扩展/子应用复用主应用账户库时，用独立环境变量（如 `V4_MAIN_DATABASE_PATH`）在主项目模块导入**之前**固定业务库路径，避免根 `.env` 的 `DATABASE_PATH` 把业务写入只读认证卷。派生自上游配置的路径只在运行时推导。
- **只读认证卷上的写操作必须 best-effort**：扩展端挂载的 `auth_accounts.db` 是只读的，`AuthService.__init__` / `CaptchaService.__init__` 的建表与 GC、`authenticate` 的 `last_login_at` / 重哈希写入、`record_audit` 的插入都可能撞 `attempt to write a readonly database`。捕获只读 `OperationalError` 并跳过（或忽略审计写入），不要让它把登录/会话校验打成 500；`record_audit` 写入前先 `_ensure_schema`，老库缺 `auth_audit_log` 表时也能落审计。
- **数值入口与上游 schema 对齐**：手写端点（非 Pydantic）容易漏掉主项目 schema 里的上/下限（如 P0 的 `amount≤1e12`、`price≤1e9`）。复制业务逻辑时同步复制边界，并为每个入口写一条边界回归。
- **参数校验先于资源查询**：端点里「查账户/查资源」应排在纯参数校验之后，否则非法输入会因资源查不到而返回 404/403，把 400 的语义吞掉，并让错误码随数据状态漂移。
- **"可配置但未接线"是缺陷，不是功能缺失**：上游服务层支持的语义（如入金流水、早停）若在调用侧没有入口，用户看到的就是错误结果（现金永远为负）。新增页面时逐项核对下游能力是否都有入口。
- **前端字段路径必须与服务端响应结构一致**：`snapshot.positions` 与 `snapshot.accounts[i].positions` 这种差异靠类型声明看不出来（`any[]` 全都通过），必须用真实响应核对一次渲染结果。
- **验证要区分"挡在前面的安全护栏"与"被护栏掩盖的缺陷"**：webhook 只允许 https、SMTP 拒绝内网地址都是正确设计；为了让链路跑通去放宽它们才是错误修复。改用外部可达接收端验证成功路径，失败路径则如实记录失败与重试次数。
- **对已登录用户，payload 里的真实 `user_id` 不是伪造**：收紧鉴权时若只认会话、拒绝一切 payload 身份，会把正常 UI 请求打成 403。判断标准是「payload 身份 == 会话身份」而非「payload 是否携带身份」。
- **按 id 直读的端点先问「有没有归属校验」**：`/x/{id}`、`/x/{id}/sub`、`POST .../run`/`cancel`/`compare` 这类按标识符取资源的接口，是横向越权高发区。读 → `_read_scope_user_id` 或 `_check_resource_owner`；写/删/触发 → `_owner_scope_user_id` 或 `_check_resource_owner`；资源是随机 id（如任务 token）也要校验，因为 id 可能经日志/SSE/截图泄漏。不匹配返回 404 而非 403，不泄露存在性。
- **`if user_id:` 是 falsy 陷阱**：`user_id=""`（`''` 遗留桶/本地模式的合法归属）会被当「不过滤」跳过 WHERE，读到全表。收窄判断一律 `if user_id is not None:`——`None`=内部/超管全表，`""`=`''` 桶，其余=该用户。
- **数值指标的 falsy 判断同样是陷阱**：`sharpe_ratio`、收益率、相关系数这类以 0 为合法值的指标，`-x if x else MAX` 会把「0.0」当成「缺失」——实测 sharpe=0（无波动策略）被判成最差 loss，TPE 因此优先挑稳步亏损的参数。判「有没有值」一律 `is not None`，只有真正缺失（`None`/`NaN`）才走兜底分支。
- **修归属校验要覆盖同一端点的每一个分支**：给 `run_id` 加了 `user_id` 过滤，但「不传 run_id → 取最新一条」的分支漏了，一样是 IDOR。按 id 直读的端点通常有「带 id」与「默认取最新/列表第一条」两条路径，两条都要收窄。
- **降级/兼容回落必须 fail-closed**：为兼容旧签名而 `except TypeError: 退回无过滤调用` 是安全漏洞——真实 bug 抛的 TypeError 也会走进该分支，静默拿到全表。正确做法是先 `inspect.signature` 判断是否支持参数，不支持时返回空（记 warning），而不是返回全量。
- **回测/绩效指标要扣掉预热段**：K 线预热（warmup）只喂指标不交易，`days = len(kline)` 把预热段算进持有期会让年化收益被系统性低估（实测 120 预热 + 120 交易时 22% 被报成 10%）。年金化、日均、换手这类按时间归一化的指标一律用「实际交易天数」。
- **脏价格要跳过而非归零**：停牌/数据源解析失败会给出 `close = 0`，用它做持仓估值会把市值归零（100% 亏损假象）、做除法会 ZeroDivisionError。取「最后一个有效价格」（`reversed()` 找首个有限正值），估值失败时标记 `price_stale` 而非假装按成本价精确计算。
- **多指标条件要算全两侧**：`ema(12) vs ma(20)` 这类双指标 DSL，若补算循环用 `period = compare_period` 覆盖了左值周期，左侧序列永远不存在，策略"回测成功"但 0 笔交易、hyperopt 还把它当合法参数。修复要同时计算 `(indicator, period)` 与 `(compare_indicator, compare_period)` 两组。
- **审计身份也必须认会话**：`audit.record(user_id=...)` 若取可伪造的 `payload.user_id`，操作会张冠李戴、审计失去追责意义。审计字段同业务字段一样走会话身份（`_actor_of`，会话优先、本地模式回落 payload）。
- **临时验收账号/数据必须可回收**：用独立用户名前缀（如 `qa_`）创建，验证后停用/删除；令牌写入临时文件后立刻清理，绝不打印、入库或留在容器里。
- **防护强度看攻击面，不是越严越好**：SSRF / 限流 / 校验这类护栏，先问两个问题——谁能触发（普通用户 vs 超管）？有没有合法的本地/内网用途（本地代理、自建服务）？例如 LLM `base_url` 只拦云元数据/CGNAT/保留段即可，封整个私网会打断 `127.0.0.1:15721` 这类文档支持的本地代理；webhook 则因为任何登录用户都能建渠道、必须封全部私网。同一类护栏在不同入口的粒度不一样，不要套同一个判定函数。
- **修一处、查全仓同族**：发现一个护栏缺口（如 `if user_id:` falsy、`user_id` 裸读 query、按 id 直读无归属），先 grep 全仓库同类写法再逐个修，不要只修报告点名的那一处——同族反模式往往散布在多个模块。
- **后台异步任务的归属要随任务携带**：`asyncio.create_task` / 守护线程里的 watcher 拿不到原始 request，身份必须在派发时作为参数传入；落库/回调用的是任务里的身份，不是当前请求的。
- **应用关闭要清理自建后台任务**：lifespan/`atexit` 里除了停调度器，还要 cancel 自己 `asyncio.create_task` 出来的 watcher/落库任务，否则进程退出时进行中的结果被静默丢弃。守护线程用 `daemon=True` 并确保内部有终态兜底。
- **mock 数据必须标记，绝不冒充真实数据**：数据源降级时返回的 `name=模拟{code}` 会被下游当真实股票名渲染；必须透传 `is_mock` + `mock_reason`，前端显示「行情降级，名称不可用」而非假名。
- **降级原因必须可诊断且并发安全**：用 `contextvars` 隔离每个请求的失败原因，进程级单值会被并发请求互相覆盖；数据源健康报告要区分「未配置」与「配置了但一直失败」。
- **人机校验的答案绝不能以文本形式存在于返回体**：SVG 的 `<text>` 节点对脚本完全可读，必须栅格化为 PNG（位图）；回归测试要断言返回体不含 `<text>`/`<svg>` 标签。
- **合并上游后必须清理误提交的嵌套副本**：`daily_stock_analysis/`、`stock_analysis/v1/` 这类 Initial commit 带入的嵌套项目副本，磁盘上删除后还要 `git rm -r` 从索引移除，否则合并时会作为冲突残留。
- **合并上游后，上游新增的测试若假设了 fork 已改掉的契约，适配测试而不是削契约**：例：上游 `test_web_auth_smoke_isolation.py` 用 password-only 登录，而本 fork 登录要求 captcha（`issue_for_test` 可造已知答案）；上游 `test_doctor_cli.py` 假设 `/api/v1/system/doctor` 免鉴权，而 fork 在 router 上挂了 `Depends(require_superadmin)`——用例应先建超管会话。改测试适配 fork 契约，不要为过测试去掉超管依赖或验证码。
- **合并上游后批量失败先分组归因**：按文件聚合失败数，再区分 (a) Windows 平台差异（macOS 安装/打包脚本测试用 `/mnt/f/...` 路径、Git Bash `cygpath` 返回 `/f/...` 与脚本的 `F:/...` 不一致、无 symlink 特权 `WinError 1314`）；(b) 本机环境串扰（仓库 `.env` 的 `LLM_CHANNELS`/`TICKFLOW_API_KEY`/`EMAIL_PASSWORD`，cc-switch 的 `ANTHROPIC_BASE_URL=127.0.0.1:15721`）；(c) 真回归。用 `ENV_FILE=<空文件>` + `env -u ANTHROPIC_BASE_URL` 复跑即可把 (b) 与 (c) 分开。
- **`main.py` import 时就执行 `setup_env()` 读仓库 `.env`**：`import main` 的子进程测试会被本机 `.env` 污染（doctor 的 `LITELLM_MODEL` 校验、notifications 报错）；screening 配置还会直接读 `_PROJECT_ROOT/.env`。测试隔离用 `ENV_FILE` 指向空文件；这是测试环境问题，不改生产加载逻辑。
- **静态 OpenAPI 产物（`docs/architecture/api_spec.json`）不要手工解冲突**：用 `create_app().openapi()` 重新生成（`json.dumps(spec, ensure_ascii=False, indent=2) + "\n"`），再用 `test_api_schema_pydantic` / `test_decision_signal_docs` / `test_stock_profile_api` 验证。
- **CI 契约测试会断言 workflow 过滤器的精确字符串**（`test_ci_workflow_contract.py`）：往 `docker` filter 里加 `update_version/**` 之类的自定义路径会直接失败——改 CI 前先跑该契约测试，确认哪些字段被钉死。
- **上游测试对模块级 patch 目标有要求**：`patch("api.v1.endpoints.auth.get_system_config_service")` 需要该名字在模块顶层 import 存在；把函数内 import 提到模块级（或保留兼容函数）才能让上游测试通过。
- **fork 文档分两层**：上游 69 个 docs 顶层文件保持上游结构；fork 独有的过程/进度文档统一放 `docs/progress/`（见 §11.1）。
- **Windows 上 `CLAUDE.md` 符号链接是已知平台限制**：`git config core.symlinks=false` 时 git 索引是 `120000` symlink、磁盘是普通文件，`scripts/check_ai_assets.py` 会失败；CI（Linux）正常。不要在 Windows 上试图用 `ln -s` 或 `New-Item -ItemType SymbolicLink` 修复（需要管理员权限），保持磁盘文件内容与 symlink 目标一致即可。

## 11.1 项目进度文档

- 阶段性改造（跨多轮、涉及部署与权限）完成后，在 `docs/` 下写一份进度文档，并在 `docs/INDEX.md` 登记；至少包含：范围、架构要点、修复清单、验收证据、**已知边界**、回滚方式。
- 验收证据必须写清样本与条件（测试数量、容器端口、外部服务名），不写「已充分测试」这类无法复核的表述。
- 已知边界要明确区分「没做」与「做了但没验证成功路径」。
- **测试结果必须在报告前重新确认**：`pytest ... | tail -3` 这类管道只取尾部时，如果日志里有告警/降级输出，汇总行可能被挤掉；要看到 `=== N passed ===` 行才算数，拿不到就重跑并 `grep -E "passed|failed"`。
- **一次性状态的归档**：被取代的过程文档（如已完结的 loop 状态、旧轮次记录）移入 `docs/` 保留历史，不要留在代码目录（如 `update_version/`）里让人误以为是活的配置。
- **进度/过程文档统一放 `docs/progress/`**：`project-progress-*.md`、`exploration-*.md`、`multiuser-docker-progress.md`、`stock-analysis-v1-retirement.md`、`update-version-loop-state-*.md` 归入 `docs/progress/`，与上游 docs 顶层文件分开；移动后同步 `docs/INDEX.md` 链接和文档内相对链接（`../CHANGELOG.md`、`../../update_version/README.md`）。
- **本机探针日志不入库**：`logs/` 下 `explore_*`/`final_*`/`uv_*`/`verify*`/`*_e2e_*.log` 是一次性取证产物（gitignored），可清理；保留运行时 `stock_analysis*.log`/`api_server*.log` 与当次全量测试日志（如 `logs/_pytest_full_YYYYMMDD.txt`）。`logs/_docker_build_*.log`、`logs/_ext_tests_*.txt`、`logs/_main_targeted_*.txt` 等一次性构建/测试日志验证完即删。
- **扩展端 `dist/` 重建后必须清理旧 hash 资产**：`update_version/frontend/dist/assets/` 里的文件名带内容 hash，每次 `npm run build` 都会换新名；旧 JS/CSS 必须从磁盘删除并让 `git status` 显示 `D`（同时 `index.html` 的引用与新文件同步）。残留的旧 bundle 会被 git 当成新增未跟踪文件或遗留资产。
- **扩展端嵌套 `.omc/` 运行态清理**：`api/v1/endpoints/.omc`、`docs/.omc`、`update_version/**/.omc` 等目录是 OMC 工具在工作目录下自动创建的运行态（`state/`、`sessions/`），gitignored；整理工作树时 `rm -rf` 这些嵌套 `.omc/state` 与 `.omc/sessions`（保留根 `.omc/notepad.md` 与 `.omc/project-memory.json`、`update_version/frontend/.omc/project-memory.json` 这三个已跟踪文件）。

## 12. 探索模式（用户说"进入探索模式"即自动执行）

**触发条件**：用户输入包含"进入探索模式"或"进入检查模式"（或语义等价表述，如"进入12h探索模式"、"帮我检查一下应用"）时，无需用户补充任何参数，直接按固定任务开工：检查应用是否有哪些代码需要修复或功能需要更新升级，自主修复和添加新功能后进行一次完整的端到端测试；使用 agent-browser 模拟人类用户进行所有选项操作；进入 12h 探索期，循环检查-修复-回归直到没有新 bug。

**执行要点**：

1. **检查与升级评估**：先扫描代码找需要修复的缺陷（渲染错误、超时缺失、护栏缺口）与值得升级的功能点（后端已有但前端未接的能力、明显缺失的 UX），列出清单后自主实施。
2. **模拟人类操作**：用 agent-browser（CDP）逐页遍历所有功能页签，真实点击/输入/切换所有选项；纯读代码不算测试。
3. **范围裁剪**：只测当前支持的功能——本机未配置的外部依赖（如未配置的推送渠道、数据源 key）跳过实测，只验证 UI 层不报错。
4. **真实 Key 测试**：尽量用 `.env` 中已配置的真实 key 发真实请求验证端到端链路（单股分析、大盘复盘、市场分析三个核心场景必须各跑一次真实数据）；密钥只在进程内使用、绝不打印或入库。
5. **边界 fuzz**：除 UI 全流程外，对核心 API 做边界输入扫描（超大值/负数/类型混淆/注入），数值入口加上限护栏（防天文数字污染统计）。
6. **遇到 bug 自主修复**：先复现取证（截图/探针输出存档），修完跑全量回归 + 对应 E2E 验证，全绿才算关闭。
7. **循环探索**：修完一轮后重新扫描（换角度：未深测的页签、API 边界、并发/时序场景），直到连续一轮无新发现才算探索期结束。
8. **探索产出**：结束时汇报发现的问题、修复清单与仍未验证的边界；可复用的经验写入记忆文件。

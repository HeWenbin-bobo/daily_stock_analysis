# AGENTS.md

本文件用于约束本仓库的默认开发流程，目标是减少重复沟通、减少返工，并让改动和当前项目结构保持一致。

如果本文件与仓库中的脚本、工作流、代码现状不一致，以实际可执行内容为准，并在相关改动中顺手修正文档，避免规则继续漂移。

## 1. 硬规则

- 遵循现有目录边界：
  - 后端逻辑优先放在 `src/`、`data_provider/`、`api/`、`bot/`
  - Web 前端改动在 `apps/dsa-web/`
  - 桌面端改动在 `apps/dsa-desktop/`
  - 部署与流水线改动在 `scripts/`、`.github/workflows/`、`docker/`
- 未经明确确认，不执行 `git commit`、`git tag`、`git push`。
- `git reset`、`git rebase`、强制推送、删除历史等改写性操作，必须用户明确指示后才可执行。
- **禁止写入上游仓库**：`upstream` remote 指向原始项目，只用于 `fetch` 同步；任何写入上游的操作——`git push upstream ...`、针对上游的 `gh pr` / `gh issue` / 评论等写操作——一律不执行。推送只允许发往 `origin`（本 fork）。本机已将 `upstream` 的 push URL 设为 `DISABLE`（`git remote set-url --push upstream DISABLE`）以从配置层面根除误推，不要恢复它。
- commit message 使用英文标题，不添加 `Co-Authored-By`；标题用 `feat:/fix:/chore:/docs:/test:` 等常规前缀，正文（如有）分块说明用户可感知的变化，不写"修复若干问题"这类模糊表述。
- 不写死密钥、账号、路径、模型名、端口或环境差异逻辑。
- **密钥/凭据绝不入库、绝不打印**：任何 API Key、token、密码不得进入 commit/push 或日志输出；提交前必查 `git status` 与 `git diff --cached`，含密钥的配置文件、日志、截图、临时文件一律排除。密钥只存在于本机 `.env`（不入库）或运行时环境变量。
- **大文件红线**：任何大于 95MB 的文件不得 commit（GitHub 硬限制单文件 100MB）。安装包、模型权重、构建产物（`dist/`、`node_modules/`）不入库。
- **瞬态状态不入库**：工作区常驻的未跟踪杂物——`.omc/`、E2E 截图（如 `e2e_*.png`）、探针/取证脚本与输出、`__pycache__/`、`update_version*/backend/data/*.db` 等运行时数据——一律勿提交；`git add -A` 后必须抽查 `git status --short` 确认它们未被暂存。
- 优先复用现有模块、配置入口、脚本和测试，不新增平行实现。
- 默认稳定性优先于“顺手优化”；非当前任务直接需要的重构、抽象和基础设施迁移一律克制。
- 新增配置项时，必须同步更新 `.env.example` 和相关文档。
- 涉及用户可见能力、CLI/API 行为、部署方式、通知方式、报告结构变化时，必须同步更新相关文档与 `docs/CHANGELOG.md`。
- 修改报告格式、报告渲染效果或 Web UI 界面时，PR 描述必须附受影响报告 / 页面截图；涉及前后差异时优先附前后对比，无法截图时说明原因与替代可视证据。
- Issue / PR 过程截图、审查截图、一次性验收截图和临时可视证据不得作为仓库文件合入；应放在 PR 描述、PR 评论、GitHub 附件、Actions artifact 或外部可访问证据链接中。产品长期文档确需保留的示意图除外，但文件名和文档语义必须脱离具体 issue / PR 编号。
- `docs/CHANGELOG.md` 的 `[Unreleased]` 段使用**扁平格式**：每条独立一行，格式为 `- [类型] 描述`，类型取值：`新功能`/`改进`/`修复`/`文档`/`测试`/`chore`；**禁止在 `[Unreleased]` 内新增 `### 类目标题`**，以减少并发 PR 的 merge 冲突。发版时由 maintainer 汇总整理成带标题的正式格式。
- `README.md` 只用于项目定位、核心能力总览、快速开始、主要入口、赞助/合作等首页级信息；非必要不更新 README，避免持续膨胀。
- 更细的模块行为、页面交互、专题配置、排障说明、字段契约、实现语义和边界条件，优先更新对应 `docs/*.md` 或专题文档，不写入 README。
- 变更中英双语文档之一时，需评估另一份是否需要同步；若未同步，交付说明里要写明原因。
- 注释、docstring、日志文案以清晰准确为准，不强制要求英文，但应与文件语境保持一致。
- 注释少而精：解释"为什么"，不复述"是什么"。
- 用户可见的 UI 文案、错误提示一律使用中文。
- 引用实测数据时注明样本量与条件（如"40 次冷连接实测 p95≈6.4s"），不脱离语境引用数字。
- 不删/不覆盖 `docs/` 与历史分析记录；发现历史数字与现状不符时先查 git 历史再下结论，不凭当前代码臆断历史行为。
- 不擅自修改 `AGENTS.md` / `CLAUDE.md` 本身：改动由 AI 提出草案、用户确认后落地。
- **督促任务**：用户下达督促任务后，每次回答末尾都要提醒该任务尚未完成，直到用户明确解除。

## 1.1 PR 标题规范（非阻断建议）

- 推荐使用 `<类型>: <修改内容>` 作为 PR 标题，例如 `fix: 修复大盘分析历史记录丢失`，优先类型为 `fix`/`feat`/`refactor`/`docs`/`chore`/`test`/`ci`。
- 标题应描述实际变更内容，建议不添加 `[codex]`、`codex`、`autocode`、`copilot` 或其他工具/agent 来源前缀。
- 该规范仅用于协作可读性与一致性提示，不应单独作为 review process blocker。

## 1.2 贡献质量底线

- 本仓库不接受以堆叠代码量、扩大 diff 面、补丁式响应 review 来替代真实设计收敛的 PR。
- 贡献质量以是否解决明确问题、是否最小化影响面、是否保持现有契约一致、是否覆盖真实风险路径为准；不以新增行数、文件数量、功能宣传或“看起来完整”为准。
- 请不要把本仓库当作低成本试验场、简历展示场或 contribution farming 场所。任何 PR 都必须证明作者理解当前系统契约，并完成基本自审、集成和验证。
- 使用 AI 辅助开发本身不是问题；问题是提交 AI 生成后未经人工语义审查、未验证、未收敛的代码。此类 PR 会按低质量提交处理。
- review 反馈后，不接受只在被指出的位置追加局部 patch。作者必须重新检查同一业务语义涉及的所有入口、配置、测试、文档、workflow 和用户可见路径。
- 如果一个 PR 在多轮 review 后仍持续出现同类契约漂移、重复 fallback、测试绕过真实风险层、PR body 与实际 diff 不一致等问题，维护者可以要求关闭重做，而不是继续逐点 review。

## 2. AI 协作资产治理

- `AGENTS.md` 是仓库内 AI 协作规则的唯一真源。
- `CLAUDE.md` 必须是指向 `AGENTS.md` 的软链接，用于兼容 Claude 生态。
- `.github/copilot-instructions.md` 与 `.github/instructions/*.instructions.md` 是 GitHub Copilot / Coding Agent 的镜像或分层补充；若与本文件冲突，以 `AGENTS.md` 为准。
- 仓库协作 skill 存放在 `.claude/skills/`，分析产物存放在 `.claude/reviews/`；前者可以入库，后者默认视为本地产物。
- 根目录 `SKILL.md` 与 `docs/openclaw-skill-integration.md` 属于产品或外部集成说明，不是仓库协作规则真源。
- 若未来新增 `.agents/skills/` 或其他 agent 专用目录，必须先明确单一真源，再通过脚本或镜像同步；禁止手工长期维护多份同义内容。
- 修改 AI 协作治理资产时，执行：

```bash
python scripts/check_ai_assets.py
```

## 3. 仓库速览

- 项目定位：股票智能分析系统，覆盖 A 股、港股、美股。
- 主流程：抓取数据 -> 技术分析/新闻检索 -> LLM 分析 -> 生成报告 -> 通知推送。
- 关键入口：
  - `main.py`：分析任务主入口
  - `server.py`：FastAPI 服务入口
  - `apps/dsa-web/`：Web 前端
  - `apps/dsa-desktop/`：Electron 桌面端
  - `update_version/`：扩展应用（独立 FastAPI :8002 + 独立前端 + 独立镜像/容器）；复用主项目 `src/ api/ data_provider/ bot/ strategies/`，读主应用认证卷、写自己的业务库
  - `.github/workflows/`：CI、发布、每日任务
- 核心职责：
  - `src/core/`：主流程编排
  - `src/services/`：业务服务层
  - `src/repositories/`：数据访问层
  - `src/services/report_renderer.py` 与 `templates/*.j2`：报告生成
  - `src/schemas/`：Schema / 数据结构
  - `data_provider/`：多数据源适配与 fallback
  - `api/`：FastAPI API
  - `bot/`：机器人接入
  - `scripts/`：本地脚本
  - `.github/scripts/`：GitHub 自动化脚本
  - `tests/`：pytest 测试
  - `docs/`：文档与说明

## 4. 常用命令

### 运行应用

```bash
python main.py
python main.py --debug
python main.py --dry-run
python main.py --stocks 600519,hk00700,AAPL
python main.py --market-review
python main.py --schedule
python main.py --serve
python main.py --serve-only
uvicorn server:app --reload --host 0.0.0.0 --port 8000
```

### 后端验证

```bash
pip install -r requirements.txt
pip install flake8 pytest
./scripts/ci_gate.sh
python -m pytest -m "not network"
python -m py_compile <changed_python_files>
```

### Web / Desktop

```bash
cd apps/dsa-web
npm ci
npm run lint
npm run build

cd ../dsa-desktop
npm install
npm run build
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

### PR / CI 证据

```bash
gh pr view <pr_number>
gh pr checks <pr_number>
gh run view <run_id> --log-failed
```

## 5. 默认工作流

1. 先判断任务类型：`fix / feat / refactor / docs / chore / test / review`
2. 先读现有实现、配置、测试、脚本、工作流和文档，再动手修改。
3. 识别改动边界：后端 / API / Web / Desktop / Workflow / Docs / AI 协作资产。
4. 先判断是否命中高风险区域：配置语义、API / Schema、数据源 fallback、报告结构、认证、调度、发布流程、桌面端启动链路。
5. 只做和当前任务直接相关的最小改动，不顺手夹带无关重构。
6. 如果发现文档、脚本、工作流描述不一致，优先信任实际代码与工作流，再决定是否顺手修正文档。
7. 改完后按下面的验证矩阵执行检查。
8. 最终交付默认要说明：
   - 改了什么
   - 为什么这么改
   - 验证情况
   - 未验证项
   - 风险点
   - 回滚方式

## 6. 验证矩阵

### CI 覆盖原则

当前仓库 CI 主要包含：

| 检查项 | 来源 | 说明 | 是否阻断 |
| --- | --- | --- | --- |
| `ai-governance` | `.github/workflows/ci.yml` | 校验 `AGENTS.md` / `CLAUDE.md` / `.github` 指令 / `.claude/skills` 关系 | 是 |
| `backend-gate` | `.github/workflows/ci.yml` | 执行 `./scripts/ci_gate.sh` | 是 |
| `docker-build` | `.github/workflows/ci.yml` | Docker 构建与关键模块导入 smoke | 是 |
| `web-gate` | `.github/workflows/ci.yml` | 前端改动时执行 `npm run lint` + `npm run build` | 是（触发时） |
| `network-smoke` | `.github/workflows/network-smoke.yml` | `pytest -m network` + `scripts/test.sh quick` | 否，观测项 |
| `pr-review` | `.github/workflows/pr-review.yml` | PR 静态检查 + AI 审查 + 自动标签 | 否，辅助项 |

若 PR 上已有对应 CI 结果，可直接引用 CI 结论；若 CI 未覆盖改动面，或本地与 CI 环境差异较大，需要补充说明本地验证与缺口。

### 按改动面执行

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
  - 适用范围：`README.md`、`docs/**`、`AGENTS.md`、`.github/copilot-instructions.md`、`.github/instructions/**`、`.claude/skills/**`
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

## 7. 稳定性护栏

- 配置与运行入口：
  - 修改 `.env` 语义、默认值、CLI 参数、服务启动方式、调度语义时，要同时评估本地运行、Docker、GitHub Actions、API、Web、Desktop 的影响。
  - 新配置优先做到“不配置也可运行，配置后增强能力”，避免叠加开关和互斥模式。

- 数据源与 fallback：
  - 修改 `data_provider/` 时，要关注数据源优先级、失败降级、字段标准化、缓存与超时策略。
  - 单一数据源失败不应拖垮整个分析流程，除非需求明确要求 fail-fast。

- API / Web / Desktop 兼容：
  - 改 API / Schema / 认证 / 报告载荷时，要同时检查后端、Web、Desktop 的兼容性。
  - 默认优先追加字段、保留旧字段或提供兼容层，避免无提示破坏现有客户端。

- 报告 / Prompt / 通知：
  - 修改报告结构、Prompt、提取器、通知模板、机器人链路时，要检查上游输入与下游消费方是否仍兼容。
  - 单一通知渠道失败不应拖垮整个分析主流程，除非需求明确要求 fail-fast。
  - 修改 `src/services/image_stock_extractor.py` 中 `EXTRACT_PROMPT` 时，要在 PR 描述中附完整最新 prompt。

- 工作流 / 发布 / 打包：
  - 修改自动 tag、Release、Docker 发布、日常分析或桌面端打包流程时，要评估触发条件、产物路径、权限边界和回滚方式。
  - 自动 tag 默认保持 opt-in：只有 commit title 含 `#patch`、`#minor`、`#major` 才触发版本号更新，除非需求明确要求改变发布策略。

## 8. Issue / PR / Skill 工作流

- 仓库内已有以下 skill，可优先复用：
  - `.claude/skills/analyze-issue/SKILL.md`
  - `.claude/skills/analyze-pr/SKILL.md`
  - `.claude/skills/fix-issue/SKILL.md`
- 如果任务明确是 issue 分析、PR 审查、issue 修复，优先按对应 skill 执行，并将产物保存到 `.claude/reviews/`。
- skill 中的命令、模板、验证顺序和交付结构必须与 `AGENTS.md` 保持一致。
- 每次进行 PR 创建 / 更新、PR 审查或 issue 分析前，必须先同步最新代码基线：先检查工作区状态并执行 `git fetch --all --prune`；若工作区干净且当前分支可 fast-forward，则执行 `git pull --ff-only`。如存在本地改动、冲突状态、未跟踪风险文件或无法 fast-forward，不得强行切分支、stash、reset 或覆盖本地状态；PR 审查 / issue 分析可改用已 fetch 的远端 refs/PR head 做分析，并在分析文档中明确记录未更新本地工作树的原因、当前本地 HEAD 与使用的远端基线；PR 创建 / 更新应先说明当前分支与目标基线差异，必要时请求用户确认 rebase、merge 或继续基于当前分支推进。
- skill 默认优先读取 CI / 工作流证据，再决定是否补本地验证。
- 除上述 PR 创建 / 更新、PR 审查 / issue 分析的安全 fast-forward 同步外，skill 不得默认执行 `git pull`、`git push`、`git tag`、`gh pr create` 等会改变远端或当前分支状态的操作；这些操作必须要求用户确认。
- PR 审查默认顺序：
  1. 必要性
  2. 关联性
  3. 标题建议（`<类型>: <修改内容>`，且不含工具/agent 前缀；不作为硬性阻断项）
  4. 描述完整性（对照 `.github/PULL_REQUEST_TEMPLATE.md`）
  5. 验证证据
  6. 实现正确性
  7. 合入判定
- 对 `fix` 类 PR，必须说明：原问题、根因、修复点、回归风险。
- 合入阻断条件：
  - 正确性或安全性问题
  - 阻断型 CI 未通过
  - PR 描述与实际改动内容实质性矛盾
  - 缺少回滚方案
  - 反复出现未收敛的契约漂移、补丁堆叠或验证证据失真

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
- **共享认证目录必须只读、业务库必须可写**：扩展/子应用复用主应用账户库时，用独立环境变量（如 `V4_MAIN_DATABASE_PATH`）在主项目模块导入**之前**固定业务库路径，避免根 `.env` 的 `DATABASE_PATH` 把业务写入只读认证卷。派生自上游配置的路径只在运行时推导。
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
- **Windows 上 `CLAUDE.md` 符号链接是已知平台限制**：`git config core.symlinks=false` 时 git 索引是 `120000` symlink、磁盘是普通文件，`scripts/check_ai_assets.py` 会失败；CI（Linux）正常。不要在 Windows 上试图用 `ln -s` 或 `New-Item -ItemType SymbolicLink` 修复（需要管理员权限），保持磁盘文件内容与 symlink 目标一致即可。

## 11.1 项目进度文档

- 阶段性改造（跨多轮、涉及部署与权限）完成后，在 `docs/` 下写一份进度文档，并在 `docs/INDEX.md` 登记；至少包含：范围、架构要点、修复清单、验收证据、**已知边界**、回滚方式。
- 验收证据必须写清样本与条件（测试数量、容器端口、外部服务名），不写「已充分测试」这类无法复核的表述。
- 已知边界要明确区分「没做」与「做了但没验证成功路径」。
- **测试结果必须在报告前重新确认**：`pytest ... | tail -3` 这类管道只取尾部时，如果日志里有告警/降级输出，汇总行可能被挤掉；要看到 `=== N passed ===` 行才算数，拿不到就重跑并 `grep -E "passed|failed"`。
- **一次性状态的归档**：被取代的过程文档（如已完结的 loop 状态、旧轮次记录）移入 `docs/` 保留历史，不要留在代码目录（如 `update_version/`）里让人误以为是活的配置。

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

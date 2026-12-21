# 项目进度：融合上游 v3.37.0（2026-12-21）

> 日期：2026-12-21
> 分支：`feature/docker-deploy-user-login`
> 基线：`f50f6c0c`（本地）← 合并 `upstream/main` `793ab637`（v3.37.0，merge-base `ef44660f`）

## 范围

将 `upstream/main` 自 `ef44660f` 起的 215 个提交（至 v3.37.0）合并进本 fork 分支。合并规模：944 个文件变更（+226,084 / −21,337），42 个冲突文件；`update_version/` 不受上游影响（上游无此目录）。合并结果已暂存（merge in progress），按 AGENTS.md 硬规则未执行 `git commit`。

上游主要变化：

- **移除 LiteLLM**（`ccea8a11`）：原生 HTTPX 多协议传输（OpenAI/Anthropic/Gemini/Azure/Cohere/Vertex），`requirements.txt` 删除 litellm/openai/orjson/mcp，删除 `tests/litellm_stub.py`。
- **新增澳股（.AX）市场**、IBKR Flex 持仓导入、企微智能机器人、只读 MCP 资源、`--doctor` 离线诊断与 `/api/v1/system/doctor`。
- **CI 重构**：`release.yml` 统一原子发布，删除 `create-release.yml` / `desktop-release.yml` / `docker-publish.yml`；`ci.yml` 新增 `docs-contract-tests`、`site-gate`、`ci-gate`、共享 `setup-backend` action；`docs-contract-tests` 按路径过滤。
- **AGENTS.md 精简**（291→124 行）：新增 §0 产品演进原则，合并 §5/§6，删除冗长细节。
- **前端**：CommandPalette、首页按日回看历史（只读，移除"删除该股票全部历史"入口）、认证竞态修复（#2638）、多语言完善。
- **文档站** `apps/dsa-site/` 新增（Astro + Starlight）。

## 关键冲突决策

| 文件/领域 | 处理 |
|---|---|
| `requirements.txt` | 取上游（删 litellm/mcp/openai/orjson），保留 fork 的 `apscheduler`、`Pillow` |
| `tests/litellm_stub.py` | 随上游删除；`test_daily_frame_missing_volume.py` 去掉 `from tests.litellm_stub import` |
| `api/v1/endpoints/auth.py` | 保留 fork 多用户端点（captcha/users/migrate-legacy）；补回上游测试依赖的 `_apply_auth_enabled` 兼容函数，并把 `get_system_config_service` 提到模块级 import（测试用 `patch("api.v1.endpoints.auth.get_system_config_service")`） |
| `api/v1/endpoints/system_config.py` | env-backup 门禁 = 上游 desktop session cookie 逻辑 + fork `require_superadmin` 超管校验 |
| `api/middlewares/error_handler.py` | 保留 fork `_json_safe`（NaN/Infinity/bytes），合并上游敏感字段脱敏 `_sanitize_validation_errors`；422 detail = `_json_safe(sanitized_errors)` |
| `api/v1/schemas/portfolio.py` | 合并两侧：`le/gt` 上限 + `allow_inf_nan=False` + `market` 含 `au` |
| `AGENTS.md` | 以上游精简结构（§0–§8）为骨架，回填 fork 独有规则（禁止写 upstream、密钥/瞬态不入库、update_version 段、§8.1–§12 调试/探索纪律） |
| `docs/architecture/api_spec.json` | 用 `create_app().openapi()` 重新生成（118→132 paths，239 schemas），不手工合并 |
| `.github/workflows/ci.yml` | 取上游新结构；保留 `docker-build-update-version` job；删除旧 `docker-publish.yml`；docker filter 不加 `update_version/**`（`test_ci_workflow_contract.py` 断言精确字符串） |
| 前端 | 删除 `AuthSettingsCard`（fork 已用 `UserManagementCard`）；`AuthContext`/`LoginPage` 合并 fork 5 参登录（username+captcha）与上游竞态守卫；`vite.config.ts` 保留 fork `--mode auth` 并套上游 `createViteConfig`；HomePage 取上游只读历史视图 |
| `src/market_analyzer.py` | `_resolve_overview_date` 融合上游 `get_market_now`（tw/au 时区） |
| `data_provider/base.py` | `volume_ratio` 取上游（均量非正保留缺失）+ 保留 fork 的「无 volume 列则跳过」 |
| `data_provider/pytdx_fetcher.py` | 合并：保留 fork `_close_client()` 防 socket 泄漏 + 上游 `last_transient_error` |
| `main.py` | 保留 fork `_install_shutdown_signal_handlers` / `_stop_api_server` / `start_api_server` 返回 handle；合并上游 `main(argv)` 与 `--doctor` 分支 |
| `docker/docker-compose.yml` | 上游端口插值 `${API_PORT:-${WEBUI_PORT:-8000}}` + 保留 fork 的 `--env-file` 说明与 `stop_grace_period: 60s` |

## 测试适配

| 文件 | 问题 | 适配 |
|---|---|---|
| `tests/test_web_auth_smoke_isolation.py` | 上游探针用 password-only 登录，fork 要求 captcha | 探针改走 `captcha_service.issue_for_test("login", "A2B3C")` + `username`/`captchaId`/`captchaAnswer` |
| `tests/test_doctor_cli.py` | `/api/v1/system/*` 在 fork 挂了 `Depends(require_superadmin)`，doctor API 用例无会话 → 401 | 用例先建超管会话并设 cookie（与 `test_auth_authorization.py` 一致） |
| `apps/dsa-web/src/contexts/__tests__/AuthContext.test.tsx` | 登录 mock 调用改 5 参 | 全部 `auth.login(...)` 调用与断言改 5 参 |
| `apps/dsa-web/src/pages/__tests__/LoginPage.test.tsx` | 双击提交用例未填 captcha | 填验证码 |
| `apps/dsa-web/src/pages/__tests__/SettingsPageSimplification.test.tsx` | 缺 `currentUser` / `UserManagementCard` mock | 补 superadmin `currentUser` 与 mock |
| `apps/dsa-web/src/pages/__tests__/HomePage.test.tsx` | fork 的「删除失败可见」用例，上游已移除删除入口 | 删除该用例（历史区只读） |
| `apps/dsa-web/src/pages/__tests__/DecisionSignalsPage.test.tsx` | 合并后 `createdAt`/`updatedAt` 重复 key | 去重保留 `recentCreatedAt` |

## 验证结果

### 自动化测试（本机实测，2026-12-21）

| 套件 | 结果 | 条件 |
|---|---|---|
| 主项目后端全量 `pytest -m "not network"` | **11081 passed**, 40 failed, 67 skipped, 4 deselected（1803s，`logs/_pytest_full_20261221.txt`） | 本机 `.env` 与 cc-switch 环境变量存在；失败全部为平台/环境类，见下 |
| 主项目前端 `tsc -b` | 0 error | — |
| 主项目前端 `npm run build` | 通过（22.7s） | — |
| 主项目前端 `vitest run` | **1883 passed / 1883**（135 files，103s） | — |
| `update_version` 后端 | **1131 passed**, 3 skipped, 1 xfailed（319s） | 仓库根执行 |
| API 契约（`test_api_schema_pydantic` / `test_decision_signal_docs` / `test_stock_profile_api`） | 62 passed | 重生成 api_spec 后 |
| CI 契约 `test_ci_workflow_contract.py` | 8 passed | 删除旧 workflow、恢复 docker filter 字符串后 |
| `test_doctor_cli.py` | 22 passed | `ENV_FILE` 指向空文件（隔离本机 `.env`） |
| `scripts/check_ai_assets.py` | 除 symlink 项外全过 | Windows `core.symlinks=false` 已知限制 |

### 40 个失败的归因（非本次改动引入）

| 文件 | 数量 | 归因 |
|---|---|---|
| `tests/test_macos_install_script.py` | 25 | Windows Git Bash 不认测试用的 `/mnt/f/...` 路径（上游 CI 为 Linux/macOS） |
| `tests/test_packaging_build_scripts.py` | 4 | Git Bash 的 `cygpath` 返回 `/f/...`，脚本拿到 `F:/...`（Windows 路径格式差异） |
| `tests/test_check_ai_assets.py` | 2 | Windows 无符号链接特权 `WinError 1314` |
| `tests/test_llm_native_resolver.py` | 3 | 本机会话环境 `ANTHROPIC_BASE_URL=127.0.0.1:15721`（cc-switch）被 resolver 当作可用 relay；`env -u ANTHROPIC_BASE_URL` 后通过 |
| `tests/test_generation_params_temperature.py` | 1 | 同上（cc-switch env） |
| `tests/test_llm_cloud_native.py` | 1 | 本机 `.env` 的 `LLM_CHANNELS=minimax` 被 `Config.from_env()` 读到；`ENV_FILE` 空文件下通过 |
| `tests/test_screening_config_env.py` | 1 | 同上（screening 配置会读 `_PROJECT_ROOT/.env`） |
| `tests/test_efinance_main_indices.py` | 1 | 本机 `.env` 配了 `TICKFLOW_API_KEY`，`DataFetcherManager.get_main_indices` 先走 TickFlow 网络源 |
| `tests/test_doctor_cli.py` | 2 | 子进程 `import main` 触发 `setup_env()` 读本机 `.env`；`ENV_FILE` 空文件下通过（修复超管会话后 22/22） |
| `tests/test_ai_review_github_api.py` | 1 | 全量运行时的测试顺序/环境串扰，单独跑 36/36 通过 |

**本地复跑干净结果的建议**：`ENV_FILE=<空文件>` 并 `env -u ANTHROPIC_BASE_URL` 再跑；CI（无 `.env`、无 cc-switch）上这些失败不会出现。

## 文件整理（2026-12-21）

| 动作 | 对象 | 原因 |
|---|---|---|
| 归档 | 9 个 fork 过程文档 → `docs/progress/`（`exploration-checkpoint`、`exploration-round5-extended`、`exploration-round6-delivery`、`multiuser-docker-progress`、`project-progress-2026-11-19/20/22`、`stock-analysis-v1-retirement`、`update-version-loop-state-2026-09-04`） | 与上游 69 个 docs 顶层文件区分开，过程/进度类文档统一归类；`docs/INDEX.md` 链接同步，`multiuser-docker-progress.md` 相对链接修正 |
| 删除 | `logs/` 下 36 个历史探针/取证日志（`explore_*`、`final_*`、`full_sweep_*`、`uv_*`、`verify*`、`pytest_explore.txt`、`ec_chrome.log`、`desktop_install.log`、`hot_analysis_e2e_*`、`pw_install2.log`、`regress_server.log`、`final_server.log`），约 11MB | 2026-07~10 的一次性探针输出（gitignored）；保留运行时日志 `stock_analysis*.log` / `api_server*.log` 与今日全量测试日志 |
| 删除 | `.playwright-mcp/`（2.7MB，234 个 2026-10 文件）、`apps/dsa-web/test-results/`（2026-10 夹具截图） | gitignored 的陈旧浏览器产物 |
| 未动 | 根目录 `package.json` / `package-lock.json`（仅 `@tailwindcss/postcss`，无引用）、`daily_stock.bat` / `stop_daily_stock.bat`（Windows 本机启动脚本）、根 `node_modules/` | fork 独有/本机便利脚本，**待用户决策**是否保留；根 `node_modules` 已 gitignore |
| 未动 | 嵌套 `.omc/state`、`.omc/sessions`（各子目录） | gitignored 工具状态，无跟踪文件 |
| 未动 | 已跟踪的 `.omc/notepad.md`、`.omc/project-memory.json`、`update_version/frontend/.omc/project-memory.json` | `.gitignore` 明确注明人工维护内容保持入库 |

## 已知边界

- **合并尚未 commit**：`.git/MERGE_HEAD` 指向 `793ab637`，944 个文件已暂存；按 AGENTS.md 未执行 `git commit`，需用户确认后提交。
- **Windows 平台失败**：macOS 安装/打包脚本测试（29 个）与符号链接测试（2 个）在 Windows 上必然失败，属平台差异，未修。
- **本机环境对测试的影响**：本机 `.env`（`LLM_CHANNELS=minimax`、`TICKFLOW_API_KEY`、`EMAIL_PASSWORD` 等）与 cc-switch 的 `ANTHROPIC_BASE_URL` 会让 8 个上游测试失败；CI 环境不受影响，未改测试去适配本机环境。
- **上游 `test_doctor_cli.py` 的 2 个 subprocess 用例**：依赖 `ENV_FILE` 指向空 `.env` 才能在带 `.env` 的本机通过；未修改上游测试逻辑。
- **`scripts/check_ai_assets.py`**：Windows `core.symlinks=false` 下 symlink 检查报错（既有平台限制），其余 9 项检查通过。

## 回滚方式

- 合并未 commit：`git merge --abort` 即可回到 `f50f6c0c`。
- 若已提交：`git revert -m 1 <merge-commit>` 或 `git reset --hard f50f6c0c`（需用户明确指示）。
- 文档归档回滚：`git mv docs/progress/<file>.md docs/<file>.md` 并恢复 `docs/INDEX.md` 链接。

## 后续建议

1. 确认后 `git commit` 收尾合并；在 CI（Linux，无 `.env`）跑一次全量验证。
2. 根目录 `package.json`/`package-lock.json` 与 `daily_stock*.bat` 是否保留/归档，待用户决定。
3. 上游 `test_doctor_cli.py` 的子进程用例可改为显式设置 `ENV_FILE` 指向空文件，避免依赖运行环境。

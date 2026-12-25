# Stage G 交接与证据：真实生成式智能组织

分支 `stage-g/real-genorg`，底座 `e4143dd`（`stage-f/real-project`），依据产品总纲 v1.2（`6a0bf1f`）。`main`、`src/` 未改。

## 1. 真实能力清单与网络边界实测
- `GET https://api.openai-next.com/v1/models`：HTTP 200，438 条（437 个非空 id）。列出不等于可调用。
- 最小真实调用（同一已授权密钥 `$STAGE_E_TEST_API_KEY`）：
  - `deepseek-v4.1-flash-1214`（deepseek）：HTTP 200，45 tokens，`available`。
  - `gpt-5.4-mini`（openai）：HTTP 200，16 tokens，`available`。
  - `glm-5.3-flash`（zhipu）：HTTP 200，21 tokens，`available`。
  - `claude-haiku-4-5`：HTTP 503（`model_not_found`）；`gemini-2.5-flash`：HTTP 503。
- 执行器：
  - `mini-swe-agent` 3.1.0（`/workspace/stage-f-evidence/indep/.venv`），`available`。
  - `codex-cli` 0.180.0（`@openai/codex`，本地安装在 `/workspace/stage-g-tools`），`available`（需 Responses API 且 `--web-search disabled`）。
- Codex 沙箱网络边界实测（外层 `bwrap --unshare-all --share-net` + 内层 `codex exec -s workspace-write`）：
  - codex 主进程可访问回环预算代理（`127.0.0.1:<port>`）；
  - 模型在 `workspace-write` 内执行的命令实测全部被拦截：外网 IP `1.1.1.1:80`（`PermissionError: Operation not permitted`）、外网 HTTPS `example.com`（DNS 解析失败）、回环 `127.0.0.1` bind 与回环 HTTP（`Operation not permitted`）。
- 证据：`docs/stage-g/evidence/capability-probes.json`。

## 2. 架构与关键加固
- `backend/stage_g/registry.py`：能力清单，区分 `available`（有真实调用成功记录）/ `unverified` / `unavailable`；费用未知记 `null`。
- `backend/stage_g/org_planner.py`：模型动态决定 `solo`/`team`、工位数、职责、模型家族、执行器、依赖与预算份额；宿主只做权威与安全准入校验。
- `backend/stage_g/org_runner.py`：按依赖拓扑执行真实工位、按份额分配步数与单工位 token 上限、记录带 SHA-256 的交接包与共享产物、宿主外部验收、独立跨家族复核、失败后保留有效产物并动态重组修复。复用 `backend/genorg/` 生命周期与 `backend/miniswe_adapter/` 沙箱与验收。
- `backend/stage_g/budget.py` + `backend/miniswe_adapter/budget_proxy.py`：单一共享 `BudgetProxy` + SQLite WAL 账本；支持流式 Responses 用量结算；支持单工位临时上限隔离（防止单个工位耗尽整队预算）；`cost_usd: null`。
- `backend/stage_g/codex_exec.py` / `seat_exec.py` / `artifacts.py` / `api.py` + `backend/orca/stage_e_mount.py` 同源挂载（`goal_web.py` 未改）。

## 3. 真实未解决多步骤任务对照（等预算：22 步 / 300,000 tokens）
任务：在隔离仓库副本上从零实现「脱敏诊断包与防篡改校验工具」（`backend/orca/diag_bundle.py` + `scripts/diag_bundle_cli.py` + `backend/orca/test_diag_bundle.py`），含运行时与轮转日志收集、密钥与本机路径脱敏且保持 JSON/JSONL 合法、符号链接与路径逃逸拦截、总字节上限截断、篡改与未脱敏密钥校验、CLI 退出码（0/2）与单测。

外部宿主验收脚本 `/workspace/stage-g-tools/accept_diag_bundle.py`（位于候选区外，10 项确定性检查）+ 宿主 `size_and_safety_gate`。

| 对照臂 | 组织形态 / 模型与执行器 | 外部验收 | 安全/大小门 | 改动文件 | 账本 Tokens | 步数 | 墙钟 | 独立复核 | 费用 |
|---|---|---|---|---|---|---|---|---|---|
| 基线 `e4143dd` | 无 | **0/10 FAIL** | — | 0 | 0 | 0 | — | — | — |
| **Arm A：动态多工位组织** | **team（3 家族）**：Gen0 `core`（deepseek+codex）+ `cli-tests`（gpt-5.4-mini+codex）→ 跨家族复核 `glm-5.3-flash`（zhipu）→ Gen1 重组 `repair-portability`（gpt-5.4-mini+codex） | **10/10 PASS**（`accepted`） | **PASS**（0 违规） | +3 | 276,863（0 未知） | 22 | 137.3 s | `cross_family`（Gen0 fail→定位缺陷；Gen1 pass） | `null` |
| Arm B1：等预算单 Agent（Stage F 默认） | solo：`deepseek-v4.1-flash-1214` + `mini-swe-agent` | **0/10 FAIL** | PASS | 0 | 269,548 | 17 | 51.6 s | 无 | `null` |
| Arm B2：等预算强单 Agent 对照 | solo：`gpt-5.4-mini` + `codex-cli`（无规划/复核/重组） | **9/10 FAIL**（`cli-exit-codes` 失败） | PASS | +3 | 258,770 | 15 | 54.7 s | 无 | `null` |

优势证据链（全部来自真实调用）：
1. **单工位上限防雪崩**：Gen0 工位 `core`（deepseek）在 84,915 tokens 处触发单工位上限停滞，但未耗尽整队预算；工位 `cli-tests`（gpt-5.4-mini）以干净上下文接手，一次交付 3 个文件达到 8/10。
2. **真跨家族独审发现真缺陷**：第三家族 `glm-5.3-flash`（zhipu）独立审查出 `scripts/diag_bundle_cli.py` 缺少 `sys.path` 引导与单测硬编码沙箱路径 `/work` 两处可移植性缺陷。
3. **动态重组保留有效产物并定点修复**：重组保留已有 3 份产物，仅派生 `repair-portability` 修改 2 个文件并正常提交，最终 10/10 通过且独审 `pass`。同等预算下的两个单 Agent 对照（含同模型同执行器的 B2）均未能通过验收。

证据路径：`docs/stage-g/evidence/benchmark-real-comparison.json`，原始目录 `benchmark-diag-genorg/`、`benchmark-diag-solo-deepseek/`、`benchmark-diag-solo-codex-gpt/`。

## 4. 回归与门禁验证
- `stage_e` 此前在隔离克隆失败的 4 项根因：`scripts/stage-e-validate-declaration.mjs` 依赖 gitignored 的 `node_modules`（`rolldown`）。在隔离目录执行 `npm ci` 后，`stage_e` **170/170** 通过。
- 验证命令：
  - `PYTHONPATH=backend python3 -m unittest stage_g.tests.test_stage_g -v`
  - `PYTHONPATH=backend python3 -m unittest discover -s backend/stage_e -p 'test_*.py'`
  - `python3 backend/orca/test_goal_web.py`
  - `(cd backend/genorg && python3 -m unittest discover -s . -p 'test_*.py')`
  - `PYTHONPATH=backend /workspace/stage-f-evidence/indep/.venv/bin/python -m unittest discover -s backend/miniswe_adapter -p 'test_*.py'`
  - `python3 scripts/permanent_locks.py fast --base-ref 7709819`
  - `python3 scripts/gate-push-scan.py .`

## 5. 剩余诚实边界
- 费用未知仍记 `null`（提供方响应不含价格）。
- Arm A 换取 10/10 通过的代价是更长墙钟（137.3s vs 54.7s）与略高 token 用量（276.9k vs 258.8k）。
- 外部 Bot 执行器尚未接线；Claude 与 Gemini 在 `/v1/models` 列出但本次真实调用返回 503。
- `POST /api/stage-g/orgs` 需显式配置 `STAGE_G_AUTHORIZED_WORKSPACES` 才会受理。

## 打磨轮（本地，基于 109d91c，随后变基到 92b873b）

新增真实最小探测（max_tokens=8）：
- `claude-haiku-4-5-20251001`：HTTP 200，返回 PONG，31 tokens，available（anthropic）。
- `kimi-k3.2-flash`：HTTP 200，返回 PONG，156 tokens（含推理），available（moonshot）。
- `claude-sonnet-4-5-20250929`：HTTP 403 account_suspended，unavailable。
- `gemini-3-flash-preview`：HTTP 503，unavailable。
- `qwen3.8-flash`：HTTP 200 但内容为空，74 tokens，不标 available。
- `grok-4.1`：HTTP 403 account_suspended，unavailable。

编排改进：能力清单给出 `(executor, model)` 实测遥测；席位提示写明候选副本没有 `.git`；候选文件在默认 40 秒内没有任何变化时停止该席位。席位若有依赖或共享同一候选目录，仍按顺序执行，避免互相覆盖。

同一未解任务、同一 22 步 / 300,000 token 上限、同一基线与外部验收，重跑 Arm A：
- 打磨后 Arm A：10/10 PASS，83.4 s，206,381 tokens，两个席位（`core-bundle` gpt-5.4-mini + codex-cli，`cli-tests` deepseek + mini-swe-agent），跨家族复核 `kimi-k3.2-flash`，无重组。
- 原 Arm A：10/10，137.3 s，276,863 tokens。
- 已记录 Arm B1：0/10，51.6 s，269,548 tokens（该数字未计入一次已转发但用量未知的 403 预留扣费 105,213）。
- 已记录 Arm B2：9/10，54.7 s，258,770 tokens。
- 墙钟从 137.3 s 降到 83.4 s，token 从 276,863 降到 206,381，但仍慢于 B2 的 54.7 s。

账本汇总：已转发且用量未知的调用，其 `chargedTokens` 计入 `ledgerSpentTokens` 和对应 `byRole.totalTokens`，并计入 `ledgerUnknownUsageCalls`。执行用的共享账本本身不变；这里修正的是汇总口径，避免漏记预留扣费。

API：非法 `orgId` 返回 400 JSON；GET 不再创建数据目录；POST 的非整数预算字段返回 400。

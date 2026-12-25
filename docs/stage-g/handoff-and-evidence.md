# Stage G 交接与证据：真实生成式智能组织

分支 `stage-g/real-genorg`，底座 `e4143dd`（`stage-f/real-project`），依据产品总纲 v1.2（`6a0bf1f`）。`main`、`src/` 未改。

## 1. 真实能力清单
- `GET https://api.openai-next.com/v1/models`：HTTP 200，438 条，其中 437 个非空 id。列出 `deepseek-v4.1-flash-1214`。列出不等于可调用。
- 最小真实调用（同一已授权密钥，chat/completions）：
  - `deepseek-v4.1-flash-1214`（deepseek）：HTTP 200，返回 PONG，45 tokens。
  - `gpt-5.4-mini`（openai）：HTTP 200，返回 PONG，16 tokens。
  - `glm-5.3-flash`（zhipu）：HTTP 200，返回 PONG，21 tokens。
  - `claude-haiku-4-5`：HTTP 503 `model_not_found`。
  - `gemini-2.5-flash`：HTTP 503。
  - 因此已验证可调用的家族有 3 个：deepseek、openai、zhipu。
- 执行器：
  - `mini-swe-agent` 3.1.0（`/workspace/stage-f-evidence/indep/.venv`），available。
  - `codex-cli 0.180.0`（`@openai/codex`，安装在 `/workspace/stage-g-tools`），真实运行成功：直接冒烟返回 PONG；作为工位在 bwrap 内、经统一预算代理创建了目标文件，账本结算 10559 tokens，未知用量 0。
  - Codex 注意：0.180.0 不再支持 `wire_api = "chat"`，必须用 responses；它默认带 web_search 工具，提供方对此返回 HTTP 400，需 `--web-search disabled`。
- bubblewrap 0.12.0 可用。外部 Bot 没有接入。
- 证据：`docs/stage-g/evidence/capability-probes.json`。

## 2. 架构
- `backend/stage_g/registry.py`：能力清单，只根据环境变量、实时列表和真实调用记录给出状态。
- `backend/stage_g/org_planner.py`：模型决定 solo/team、工位数、职责、模型、执行器、依赖、预算份额；宿主准入检查模型是否在清单内、路径范围、禁止联网、预算份额之和 ≤ 1、依赖无环。
- `backend/stage_g/org_runner.py`：按依赖顺序执行真实工位，交接共享产物，宿主验收，独立复核，失败后重组（保留有效产物与失败证据）。复用 genorg 的提案准入与生命周期。
- `backend/stage_g/budget.py`：一个共享 `BudgetProxy` + SQLite 账本。工位代理的上游指向共享代理，规划、工位、复核、重组的调用都记入同一上限。费用未知记 `null`。
- `backend/stage_g/codex_exec.py`：Codex 工位，bwrap 内运行，只看到占位密钥。
- `backend/stage_g/artifacts.py`：按 SHA-256 存储的共享产物与来源记录。
- `backend/stage_g/api.py` + `stage_e_mount.py` 的最小分发。
- `budget_proxy.py` 小改：流式 Responses 响应也能按实际用量结算（原逻辑会按预留量计）。miniswe_adapter 28/28 通过。
- 复核独立性：规划器选的复核模型若与工位同家族，宿主改选一个已验证的其他家族模型，并记录 `reviewerSelectedBy`。标签始终按实际模型计算。

## 3. 真实对照
任务：只运行 `snapshot_loop.py` 时让 `context-log.jsonl` 有上限。每臂上限 16 步、200,000 tokens。

基线事实：`e4143dd` 已经满足该要求。预置 535,440 字节日志后运行 `--once`，日志轮转到 `.1`，当前文件 440 字节，连续多轮不变；热点测试 7/7 通过。

| 项目 | A 动态组织 | B 等预算单 Agent |
|---|---|---|
| 规划决定 | 模型选择 solo，1 个工位 `impl`，mini-swe-agent，deepseek | 固定单工位，mini-swe-agent，deepseek |
| 宿主验收 | 通过 | 通过 |
| 文件改动 | 无 | 无 |
| candidateRevision | cr-e249b830f9a2f3b95fec | cr-e249b830f9a2f3b95fec |
| 账本 tokens | 95,611（规划 16,194 + 工位 78,626 + 复核 791） | 123,383 |
| 计入步数的调用 | 8 | 10 |
| 墙钟 | 49.3 s | 48.0 s |
| 工位进程 | 退出码 1：下一次调用被调用前 token 预留门拒绝 | 同左 |
| 复核 | `glm-5.3-flash`，cross_family，判定 pass | 无复核工位 |
| 费用 | null（unknown） | null（unknown） |

结论：质量打平。两边都没有改文件，也都通过同一套外部验收，因为基线本身已满足任务。A 用的 tokens 更少，但 A 包含规划与复核开销后仍少于 B。这不是组织协作带来的收益证明：模型对本任务选择了 solo，真实运行没有出现多工位交接或重组。多工位交接与重组只在本地 mock 上游的测试中验证过。

证据：`docs/stage-g/evidence/benchmark-real-comparison.json`，原始记录在 `benchmark-arm-genorg/` 与 `benchmark-arm-solo/`。

## 4. 验证命令
```
PYTHONPATH=backend python3 -m unittest stage_g.tests.test_stage_g -v
PYTHONPATH=backend python3 -m unittest discover -s backend/stage_e -p 'test_*.py'
python3 backend/orca/test_goal_web.py
PYTHONPATH=backend /workspace/stage-f-evidence/indep/.venv/bin/python -m unittest discover -s backend/miniswe_adapter -p 'test_*.py'
python3 scripts/permanent_locks.py fast --base-ref 7709819
```

## 5. 缺口
- 真实对照任务在基线上已经完成，区分度低；需要一个基线尚未解决的低风险任务才能比较组织收益。
- 真实运行中工位因预留门提前结束，没有正常提交。
- Codex 工位需要宿主网络命名空间访问回环代理（`--share-net`），命令级网络隔离依赖 Codex 自身沙箱，未单独验证。
- POST 启动需要配置 `STAGE_G_AUTHORIZED_WORKSPACES`。
- 外部 Bot 未接入。
- Claude 与 Gemini 在列表中，但本次真实调用失败。

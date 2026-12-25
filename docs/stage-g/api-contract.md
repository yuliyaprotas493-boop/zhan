# Stage G 同源接口契约 · stage-g.api/1

挂载位置：D 阶段 `backend/orca/goal_web.py` 经 `backend/orca/stage_e_mount.py` 分发 `/api/stage-g/*`（`goal_web.py` 未改动）。与 `stage-f.backend-contract/1` 使用同一 owner key、同一回环与同源规则。

## 鉴权
- Host 必须是 `localhost` 或 `127.0.0.1`，否则 403 `{"error":"forbidden"}`。
- GET：`Authorization: Bearer <owner key>`，或有效的同源会话 cookie。
- POST：必须带 owner key 或同源会话 cookie，且 `Origin` 必须等于 `http://<Host>`，`Content-Type: application/json`。
- 数据目录：goal_web 配置的 `dataDir/stage-g/<orgId>/org.json`。

## 端点
| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/stage-g/capabilities` | 真实能力与资源清单。`?live=0` 跳过 `GET /v1/models`。 |
| GET | `/api/stage-g/orgs` | 组织运行摘要列表 `{orgs:[...]}` |
| GET | `/api/stage-g/orgs/<orgId>` | 一次组织运行的完整记录 |
| GET | `/api/stage-g/benchmarks` | 已记录的真实对照（动态组织 vs 等预算单 Agent） |
| POST | `/api/stage-g/orgs` | 授权启动一次真实运行，返回 202 `{orgId, status:"running"}` |

## capabilities 字段
- `models[]`：`id, model_family, status, statusBasis, route, funding, cost_basis, cost_usd`。
  - `status`：`available` 仅表示有真实调用成功记录；`unverified` 表示只在 `/v1/models` 列出、尚未真实调用；`unavailable` 表示密钥缺失或真实调用失败。
  - `cost_usd` 恒为 `null`（费用未知不当 0），`cost_basis` 为 `unknown`。
- `modelFamiliesObserved`、`modelFamiliesVerifiedCallable`。
- `executors[]`：`mini-swe-agent`（版本实测）与 `codex-cli`（外部成熟 Agent CLI）。
- `sandboxes[]`：bubblewrap 实测。
- `bots[]`：外部 Bot 未接入，状态 `unavailable`。
- `workspaceBoundaries`、`missing_gaps[]`、`liveProbe`（HTTP 状态与列出数量，不含密钥）。

## orgs/<orgId> 字段
- `status`：`running` / `accepted` / `not_accepted` / `plan_rejected` / `error`。
- `plans[]`：模型原始决定 `decision`、宿主准入 `admission {ok, errors, plan}`、调用回执。`plan.mode` 为 `solo` 或 `team`，工位数由模型决定。
- `seats[]`：`seatId, role, responsibility, model, modelFamily, executor, dependsOn, budgetShare, status, exitStatus, returncode, modelCalls, tokens, changes, artifacts`。
- `handoffs[]`：交接内容与产物 SHA-256。
- `reorganizations[]`：`preservedValidArtifacts`、`failureEvidence`、重组决定与准入结果。
- `reviews[]`：`reviewerModel, workerModels, independence`（`cross_family` / `same_family` / `unknown_family`）、`verdict`、`reviewerSelectedBy`。
- `acceptance[]`：宿主在沙箱外的确定性验收，绑定 `candidateRevision`。
- `artifacts[]`：`name, sha256, bytes, producerSeat, kind, at, provenance, preview`。
- `budget`：统一账本 `ledgerSpentTokens`、`stepsUsed`、`byRole`、逐次 `calls`；`cost_usd: null`。
- `genorg` / `genorgSnapshot`：复用的 genorg 属主与生命周期记录。

## POST /api/stage-g/orgs
请求体：
```json
{"goal": "...", "sourceDir": "/authorized/path", "arm": "genorg", "orgId": "optional",
 "maxSteps": 16, "maxTotalTokens": 200000, "maxReorganizations": 1,
 "acceptanceChecks": [{"id": "check", "command": "shell command run by host in candidate"}],
 "plannerModel": "deepseek-v4.1-flash-1214"}
```
- `sourceDir` 必须位于 `STAGE_G_AUTHORIZED_WORKSPACES`（冒号分隔）之内，否则 403。未配置时一律拒绝。
- `maxSteps` 上限 18，`maxTotalTokens` 上限 300000，`maxReorganizations` 上限 2。
- `arm`：`genorg`（模型动态组织）或 `solo`（固定单 Agent 对照臂）。
- 运行在后台线程执行；用 GET `orgs/<orgId>` 轮询。

## 稳定性

- `orgId` 只接受 `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`，且不能包含 `..`。非法值返回 400 `{"error":"invalid orgId"}`；合法但不存在的 id 返回 404。
- GET 只读，不创建 `dataDir/stage-g`。空目录时 `GET /api/stage-g/orgs` 返回 `{"orgs":[]}`，列表按目录名排序。
- POST 非法 JSON、超过 1,000,000 字节、缺少 `goal`/`sourceDir`、非法 `orgId`、非整数预算字段，返回 400 JSON。

# E 阶段第 3 路：生成式执行环境（Generative Runtime）设计与实装说明

- 基线：`task/d3-muse-validation@7709819`
- 分支：`stage-e/track-3-runtime`（独立分支，不改 `main`、不碰 Muse 的 D 阶段验收文件）
- 实现：`backend/runtime-rust/`，独立 Rust crate `gen-runtime`，**零第三方依赖**，不修改 `backend/core-rust` 任何文件
- 本文是可交叉审查的设计 + 诚实的实装范围说明。设计、候选与真实运行证据分开标注。

## 1. 依据（读过的原文与源码）

- `AGENTS.md`：main 冻结、独立分支、底层优先 Rust、8GB 单机、真通才说真通、不重放结果不明的调用。
- `docs/生成式组织研发总纲.md` 第七节：长远方向延伸到“函数与模块、微服务、容器、虚拟机乃至不同受信计算资源；它们是不同粒度的能力载体”；现阶段保留单机和 Rust/Python 底座，不提前实施分布式容器集群；“不能把生成候选当真实执行”；协议只描述运行时确实需要理解和核验的结构。第二节：组织或架构建议不产生新的执行权限。
- 逐字稿续接须知：函数/微服务/容器/虚拟机多粒度架构是愿景，不是当前承诺全部实施的范围。
- 现有执行层源码：`backend/dispatch/os_sandbox.py`（零 Docker 的 bwrap / sandbox-exec 沙箱：只读系统目录、只读写绑定工作区、默认断网、环境变量白名单、无引擎时 fail-closed）、`backend/core-rust`（零依赖单二进制、/proc 实时进程扫描 `live_proc.rs`）。本路沿用同一套沙箱边界与零依赖风格，在独立 crate 中实现，不改 D 阶段代码。

## 2. 定位

执行环境回答一个问题：**智能生成的工作结构里，某一步需要“做一件真实的事”时，由谁、在什么边界内、花多少资源把它做出来，并留下可核验的事实。**

它不决定组织，也不决定界面；它提供一份**能力目录**（类似 GenUI 的能力目录）供内核/组织选择与组合，并用确定性规则核验每次调用。生成的调用请求只是候选，只有通过授权、水位、沙箱后真实执行并产出回执，才算发生。

## 3. 统一能力抽象

### 3.1 Capability Descriptor（能力描述）

| 字段 | 含义 |
|---|---|
| `id` | 稳定标识，如 `fn.fs.read`、`mod.py-echo` |
| `tier` | 执行层级：`function` / `module` / `command` / `service` / `container` / `vm` |
| `binding` | 载体绑定：`builtin`（进程内函数）、`module`（解释器 + 工作区内模块文件）、`command`（固定 argv 前缀）、`service`（启动 argv 模板 + 就绪路径）、`provider`（容器/VM 提供者） |
| `effect` | 副作用等级 `read < write < exec` |
| `needsNetwork` | 是否需要外网 |
| `timeoutMs` / `memoryLimitMb` | 该能力的默认上限（调用方可调小，不可调大） |
| `available` / `availability` | 运行时探测出的真实可用性及原因 |

能力可由注册文件（JSON `capabilities[]`）声明式追加，`--registry FILE` 可多次指定。声明式绑定只能引用已登记的 binding 类型；argv 始终是数组逐项传递，不经 shell 拼接。

> 任务中的 “Local Command” 在本设计中作为独立 tier `command` 列出，语义上属于“模块/进程”粒度的本地载体；tier 不是封闭枚举，新载体通过新 binding + Provider 接入。

### 3.2 Execution Tier 与当前实装范围（诚实标注）

| Tier | 状态 | 实装内容 |
|---|---|---|
| Function | **已实装，真实运行** | 进程内函数：`fn.echo`、`fn.text.stats`、`fn.fs.list`、`fn.fs.read`、`fn.fs.write`、`fn.sha256`（自研 SHA-256），路径限定在工作区内 |
| Module | **已实装，真实运行** | 工作区内模块文件经解释器执行；整个 `input` 以 JSON 写入模块 stdin；stdout 若为 JSON 则解析为 `output` |
| Command | **已实装，真实运行** | `cmd.python3`、`cmd.node`、`cmd.sh-script`（脚本必须在工作区内） |
| Service | **已实装，真实运行** | 启动本地 HTTP 服务（绑定 127.0.0.1），轮询就绪，按 `input.steps` 顺序发真实 HTTP 请求，记录每步状态码/响应体，结束后**回收整个进程树**。内置 `svc.python-http`（静态文件服务） |
| Container | **仅 Provider 接口，未实装** | `TierProvider` trait；`UnimplementedProvider` 探测 docker/podman 是否存在，但一律返回 `unavailable: not_implemented` |
| VM | **仅 Provider 接口，未实装** | 同上，探测 qemu/firecracker |

容器/VM 不把“宿主装了引擎”说成“运行时能驱动”，也不返回模拟结果。

### 3.3 TierProvider 接口

```rust
pub trait TierProvider: Send + Sync {
    fn name(&self) -> &str;
    fn tier(&self) -> Tier;
    fn probe(&self) -> (bool, String);          // (可执行?, 说明)
    fn execute(&self, req: &ProviderRequest) -> Result<Json, String>;
}
```

后续接入容器/VM 时实现该 trait 并注册到 `registry.providers`，上层调用契约不变。

## 4. 对外统一调用契约 `gen-runtime/1`

### 4.1 请求

```json
{
  "invocationId": "inv-0001",
  "capabilityId": "mod.py-echo",
  "input": { "args": ["a"], "x": 7 },
  "limits": { "timeoutMs": 5000, "memoryMb": 256 },
  "grant": {
    "capabilities": ["mod.py-echo"],
    "tiers": ["module"],
    "maxEffect": "exec",
    "workspace": "/abs/path/to/worktree",
    "allowNetwork": false,
    "sandbox": "required"
  }
}
```

- `invocationId`：`[A-Za-z0-9._-]{1,128}`，幂等键。建议由第 5 路（连续性）或内核按目标/步骤生成并持久化。
- `grant` 由**授权方**（调度/内核，依据用户授权）填写，**不是模型输出**。缺失即拒绝（默认拒绝）。模型可以提出调用候选，但不能自己扩大 grant。

### 4.2 回执（Receipt）

每次调用输出一份 JSON 回执，并原子写入 `<state-dir>/receipts/<invocationId>.json`：

`contract, invocationId, capabilityId, tier, status, reason?, workspace, sandbox, limits, exitCode, signal?, stdout, stderr, stdoutTruncated, stderrTruncated, output?, steps?（service）, port?（service）, recycled?（service）, peakTreeRssKb, processDurationMs, durationMs, hostBefore, hostAfter, replayed?, argv?, finishedAtMs`

`hostBefore/hostAfter` 含 `memTotalKb, memAvailableKb, processCount, load1, runtimeRssKb`。

### 4.3 状态与退出码

| status | 含义 | 退出码 |
|---|---|---|
| `succeeded` | 真实执行成功（进程退出码 0 / 服务各步符合期望） | 0 |
| `failed` | 执行失败（非零退出、服务步骤不符等） | 1 |
| `denied` / `invalid` | 授权不足、路径越界、请求非法 | 2 |
| `timed_out` | 超时，进程树已 SIGKILL | 3 |
| `unavailable` | 能力存在但当前不可执行（如容器/VM 未实装、解释器缺失） | 4 |
| `circuit_open` / `resource_rejected` | 熔断中 / 资源水位或并发上限拒绝接纳 | 5 |
| `memory_exceeded` | 执行树 RSS 超上限，已杀死 | 6 |
| `unknown` | 上次已开始但无回执（崩溃），**不重放** | 7 |

### 4.4 CLI

```
gen-runtime catalog   [--registry FILE]...
gen-runtime invoke    (--request FILE | --stdin) [--state-dir DIR] [--registry FILE]...
                      [--min-available-mb N] [--max-concurrent N] [--max-processes N]
                      [--max-output-bytes N] [--breaker-failures N] [--breaker-cooldown-ms N]
gen-runtime receipt   <invocationId> --state-dir DIR
gen-runtime resources
```

第 4 路前端可直接把回执与 catalog 当作真实工作状态投影：`status` 是唯一结果来源，界面不猜进度。

## 5. 授权与沙箱策略

执行顺序：幂等检查 → 授权（默认拒绝）→ 可用性 → 熔断 → 资源水位/并发接纳 → 标记 started → 真实执行 → 回执落盘。

1. **默认拒绝**：无 `grant`、能力不在 `grant.capabilities`（`*` 表示全部已登记能力）、tier 不在 `grant.tiers`、`effect` 超过 `grant.maxEffect`（默认 `read`）、需要网络但 `allowNetwork` 非 true —— 一律 `denied`。
2. **工作区边界**：`grant.workspace` 必须是存在的目录且不能是 `/`。函数路径拒绝绝对路径、`..`，并解析符号链接防止逃逸。命令/模块参数中含 `..` 段，或绝对路径不在工作区/系统只读目录/`/tmp`/`/dev` 内，拒绝。
3. **OS 沙箱（Linux bwrap）**，与 `os_sandbox.py` 同一边界：只读绑定 `/usr /lib /lib64 /bin /sbin /etc/ssl /etc/ca-certificates`，独立 `/dev`、`/proc`、tmpfs `/tmp`，只有工作区读写绑定；`--unshare-pid/ipc/uts`，默认 `--unshare-net`；`--die-with-parent --new-session`。环境变量清空后只保留 `PATH/LANG/LC_ALL/TERM`，`HOME` 指向工作区。
4. **fail-closed**：默认 `sandbox: required`，没有 bwrap 即拒绝；只有同时给出 `sandbox: none` 和 `allowUnsandboxed: true` 才允许裸跑（回执标 `unsandboxed_explicit`）。macOS sandbox-exec 尚未接入本 crate。
5. **服务层例外（明示）**：本地服务需要宿主经回环访问，因此 Service 层使用 bwrap 文件系统隔离但**不** `--unshare-net`；服务只绑定 127.0.0.1。这意味着服务进程理论上可发起外连，后续可用独立网络命名空间 + 端口转发收紧。
6. 边界声明：这是进程/文件系统隔离，不保证抵御内核漏洞；凭据不应放入工作区。

## 6. 8GB 单机资源水位、监控与熔断

- **接纳水位**。默认在 `MemAvailable < 768MB`、宿主进程超过 4096 或同一 state-dir 并发执行至少 4 个时拒绝。并发按 `running/` 标记判断，持有进程已死则自动回收。拒绝不落回执，条件恢复后同一 invocationId 可再执行。
- **进程与 PID 分开检查**。自 9ea27e9 起，已知 PID 余量少于 16 直接拒绝。只在使用默认进程水位，且能核实用户、宿主和 cgroup 各级可用任务槽均至少 4096 时，才从进程负载中扣除已退出但尚未回收的进程。显式设置进程上限、余量不明或不足时仍按全部进程计数。无可用进程样本也拒绝。见 [capacity.rs](../../backend/runtime-rust/src/runtime/capacity.rs) 和[实测](../batch3/round22/regression/runtime24-test.log)。
- **执行中监控**：每 10ms 采样执行树（根进程后代 ∪ 同进程组，覆盖 bwrap 新会话）的 `VmRSS` 之和，记录峰值 `peakTreeRssKb`；超过 `memoryMb` → 杀整棵树，`memory_exceeded`。用 RSS 监控而非 `RLIMIT_AS`，因为 Python/Node 会预留大量虚拟地址空间。
- **超时**：超过有效超时 → 杀整棵树（含孙进程），`timed_out`。
- **输出上限**：stdout/stderr 各默认最多保留 256KB，超出截断并标记。
- **熔断器**：按能力计连续失败（failed/timed_out/memory_exceeded），默认连续 3 次打开，冷却 30s 后半开放行一次；成功清零。状态存 `<state-dir>/breaker.json`。
- **回收**：正常结束、超时、超内存、服务调用结束都会清理执行树，避免 8GB 机器上残留进程。
- **幂等与不重放**：已有回执 → 原样返回并标 `replayed: true`，不重新执行；只有 `started/<id>` 没有回执 → `unknown`，不重放。注意：`denied` 也会落回执，同一 invocationId 修正授权后需换新 id。
- **成本**：运行时自身零依赖、release 二进制约 834KB，常驻 RSS 约 3MB；不调用任何付费 API，额外支出 $0。

## 7. 实测证据（本机 Linux 6.12，bwrap 可用）

命令：

```
cd backend/runtime-rust
cargo build --release
cargo test
```

`cargo test`：单元测试 1 通过；集成测试 **14 通过 / 0 失败**（集成测试通过 CLI 驱动真实进程、真实 bwrap、真实本地 HTTP 服务）。覆盖：

- catalog 如实标注 container/vm 为 `provider_interface_only`
- Function：文本统计、SHA-256 标准向量、写文件落盘、只读授权下写被拒、`..` 与符号链接逃逸被拒
- Module：真实 python 模块，stdin 收到 input JSON，PID 命名空间内 pid=2，HOME 指向工作区
- Command：脚本执行；沙箱内根目录无 /home /root，/etc 只有证书目录；默认断网（`Network is unreachable`）；/usr 只读；参数越界拒绝；非零退出码如实记录
- Service：真实 HTTP GET/POST 两步、峰值 RSS、结束后无残留进程；期望状态不符 → failed
- 超时：含孙进程 `sleep` 的进程树被整体杀死，无残留
- 内存：分配 300MB、上限 100MB → `memory_exceeded`
- 水位/进程数/并发上限拒绝；缺 grant、能力未授权、tier 未授权、未知能力、未显式允许的 unsandboxed → denied
- 容器/VM → `unavailable: not_implemented`
- 幂等重放不重复执行；started 无回执 → unknown 且不执行
- 熔断：连续 3 次失败后 `circuit_open`，冷却后放行
- 输出截断；4 路并行调用状态文件不损坏

性能抽样（release，本机）：`cmd.python3 -c 'print(1)'` 含 bwrap 启动约 24–26ms，执行树峰值 RSS 约 11.5MB；进程内函数 < 1ms。

## 8. 与其他四路的集成要点

- **第 1 路 内核**：从 `catalog` 读取可用能力（含 `available`），生成执行方案时只能引用 `available: true` 的能力；容器/VM 只能作为候选方案出现，不能宣称执行。
- **第 2 路 组织**：工位/执行者的能力调用统一走 `invoke`；grant 由组织层按授权身份签发，临时执行者不因被生成而获得更多能力。
- **第 4 路 前端**：以回执为真实状态来源展示 status/耗时/峰值内存/沙箱模式/拒绝原因；`unavailable` 显示为未接通。
- **第 5 路 连续性**：`state-dir` 即执行现场：`receipts/`、`started/`、`breaker.json`；新会话用 `gen-runtime receipt <id>` 接手，`unknown` 必须人工或上层核验，不自动重发。
- 总负责人集成时，本路只新增 `backend/runtime-rust/**` 与 `docs/stage-e/track-3-runtime.md`，不与其他路文件重叠。

## 9. 已知限制与下一步

- 容器/VM 仅接口；Service 层未隔离网络命名空间；macOS sandbox-exec 未接入。
- 并发槽位检查是“读目录计数”，高并发下可能轻微超额；可改为文件锁。
- 内存监控为 10ms 采样，极短的内存尖峰可能漏采。
- 参数路径检查是启发式（检查 `..` 段与绝对路径），最终边界仍由 bwrap 文件系统隔离保证。
- 尚未接入真实模型生成的执行方案做端到端贯通（需与第 1、2、5 路集成）。

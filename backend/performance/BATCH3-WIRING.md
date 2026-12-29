# 第三批 · 接线、回退和复现

基于 integration/batch2-v1 的 25429370a455fc7f1d9177128e66470ca02c3ed6。仅提交性能模块、基准、证据及 [独立接线补丁](patches/lifecycle.patch)。原有公共文件、performance.port 和批次 v1 契约保持原样。应由总架构师在新的集成候选检出先引入本批源码，再决定是否应用补丁。不要把 evidence 中的历史失败差异用于接线。

## 最小接口差异

| 位置 | 修改 | 目的 |
|---|---|---|
| backend/stage_g/budget.py | 复用原构造签名，导入 LifecycleProxy，启动后初始化失败也关闭。增加 UnifiedBudget.verify_closed(summary) | 在预算对象内检查稳定快照和逐笔共享回执，编排层无需知道账本结构 |
| backend/miniswe_adapter/runner.py | 相同构造替换，构造代理之后的模型初始化失败立即停止，执行及恢复使用 finally 回收，成功返回前 require_clear | 对真实席位子进程生效，只换父进程对象无法消除席位等待 |
| backend/stage_g/org_runner.py | _finish 先关闭，再生成原摘要并调用 verify_closed，保留最外层 finally | 避免最终预算变化发生在 accepted 已写出之后。任何未决均不得通过。已阻断的任务保留原原因 |

```sh
git apply --check backend/performance/patches/lifecycle.patch
git apply backend/performance/patches/lifecycle.patch
PYTHONPATH=backend python3 -m unittest -v performance.test_batch3_wiring stage_g.tests.test_stage_g \
  stage_g.tests.test_admission stage_g.tests.test_scan miniswe_adapter.test_budget_identity \
  miniswe_adapter.test_batch2_b_send_once
```

- 接线后共享和席位各自经过 LifecycleProxy → 当前集成 WakeBudgetProxy → 当前 BudgetProxy 的原 handler。保留原 reserve、原子 mark_dispatched、上游请求、payload_hash、settle、成本上界、池和成员租约、生命周期及冲突处理。无第二份账本，未引入上一轮 VersionLedger。共享控制器与本地席位控制器仍隔离。只读终检不赋予任何新权限。
- 每个代理有独占宿主所有者。关闭前停止发放新工作，等待所有调用者完成。席位先排空，导入日志后再排空共享层。禁止在 handler 或持账本锁时调用 stop。关闭闸门后通过 socketpair 唤醒阻塞的 selector，打断尚未预留的半包。已准入请求继续走原上游超时和结算。先收监听线程，再等请求线程，最后关闭数据库。原监听器故障、挂账、冲突、要求已知价格时缺价、超额和证据不一致均须阻断。停机后只读核对使用新连接。合法迟到回执按原权威流程核对，旧终态与新事实不一致时转人工核对。不得以调用超时为由重发或退款。合法长请求会延长排空时间，未承诺任意请求在固定毫秒内关闭。
- require_clear 对共享摘要额外要求调用与实际行的租约、回执、费用、用量、派发状态和负载摘要齐全。缺失旧证据、历史余额不能直接归属、超出所支持的生命周期形态时可能保守拒绝，交预算负责人复核。验收脚本还在宿主侧单独打开所有物理账本，检查两层负载哈希和费用。该额外审计没有作为生产接线提交。先在可保留全部原始证据的候选环境试装，禁止未核对事项自动放行。
- 长任务可单独试验将共享构造点改为 BoundedProxy，默认八个请求槽。仅在同一预算、同一凭据、同一授权代和同一运行内复用，席位和上游均不能变。每个线程复用集成版自己的线程本地连接。上限包含空闲半包，超额连接在准入之前断开，调用方仍须保留不明结果并禁止自动重试。必须由宿主做背压，先预留排空余量再开启，否则保留 LifecycleProxy。不要跨席位进程共用监听、工作线程、SQLite 连接或账本。
- tuned 是隔离子进程的研究组合。仅在固定 POSIX 私有静止目录启用 workspace_pair.copy_pair，两个新根同时成功后才可发布。动态输入、并发改写、链接、挂载别名和未授权根禁用。org_runner 的两个全读绑定使用 fresh_tree，stage_g.scan.tree_hashes 使用 artifact_walk.hashes，host_acceptance 两次版本和两次目录枚举分别用 host_walk.revision 与 inventory。各自重新读盘，保留原安全闸门、功能命令前后独立取证、审查内容及跨家族规则。任何读取错误或终检分歧即隔离并按原版独立全量核对。测试中的 patch 只能用于专用进程。工作区、遍历和组织存储均未写进上述生命周期补丁。

## 回退

停止新准入，在途请求按原规则排空。核对本地和共享账本、待核租约、产物及事件，无法排空则保留原目录和数据库供恢复。未决不得清空。先停掉可选请求池，必要时新任务切回旧构造点。确认无其他未合入的同文件修改后可用 `git apply -R --check backend/performance/patches/lifecycle.patch` 及 `git apply -R backend/performance/patches/lifecycle.patch`。已提交的接线独立回退该接线提交。二进制、账本结构及公共协议无需转换。对于组织实验库禁止直接改回 JSON 双写。先停写，打开同一读事务核对快照、事件与原始字节，另行审批迁移。

## 在干净检出复现

需要 Linux、procfs、cgroup v2、Python 3.12、Rust 1.88、Git 完整历史和环回网络。不读取生产配置，代理绕过 127.0.0.1。下列命令只创建临时检出和临时数据。若 Git 未包含旧提交，先 fetch 两条研发分支及公共集成分支。对照中的 Rust 运输统一为一次性 CLI，避免常驻子进程持有管道干扰资源核对，保留所有原判定。

```sh
set -eu
export PYTHONPATH=backend PYTHONHASHSEED=0
S=$(mktemp -d)
D="$S/results"
mkdir -p "$S/build/backend" "$D" "$S/tmp"
export TMPDIR="$S/tmp"
cp -R shared "$S/build/"
cp -R backend/core-rust backend/stage-e-json-rust backend/runtime-rust backend/genkernel-rust "$S/build/backend/"
cargo build --offline --release --manifest-path "$S/build/backend/core-rust/Cargo.toml"
export CONSOLE_CORE_BIN="$S/build/backend/core-rust/target/release/console-core"
git worktree add --detach "$S/first" 0f057e5533f7ca0a09e28d92e3fa2f5d429059e6
git worktree add --detach "$S/prev" 681fda3b9ceb6d6975ada88373ab175fcbc3ef17
git worktree add --detach "$S/wired" 25429370a455fc7f1d9177128e66470ca02c3ed6
p=backend/performance
for f in lifecycle host_walk artifact_walk test_batch3_wiring
do
  cp "$p/$f.py" "$S/wired/$p/"
done
rustc --edition=2021 -O --crate-type cdylib "$S/prev/$p/indent.rs" -o "$S/previous-indent.so"
rustc --edition=2021 -O --crate-type cdylib "$p/indent.rs" -o "$S/indent.so"
rustc --edition=2021 -O "$p/pack_writer.rs" -o "$S/pack-writer"
b=scripts/benchmark-batch3-performance
python3 scripts/benchmark-batch2-e-close.py --nested --pairs 2 --modes baseline wake > "$D/pilot.jsonl"
git -C "$S/wired" apply "$PWD/$p/evidence/batch3/patch-v1.diff"
python3 "$b.py" --trees "$S" --pairs 1 --modes wired tuned pool previous first integration > "$D/smoke.jsonl"
python3 "$b.py" --trees "$S" --pairs 10 --modes first previous integration wired tuned pool > "$D/chain.jsonl"
python3 "$b.py" --trees "$S" --pairs 4 --modes integration shared_only seat_only wired > "$D/layers.jsonl"
python3 "$b-load.py" --pairs 3 > "$D/load.jsonl"
python3 "$b-load.py" --chain "$S" --count 128 > "$D/delivery.jsonl"
python3 "$b-storage.py" --root "$S" > "$D/storage.jsonl"
git -C "$S/wired" apply -R "$PWD/$p/evidence/batch3/patch-v1.diff"
git -C "$S/wired" apply "$PWD/$p/patches/lifecycle.patch"
python3 "$b-width.py" > "$D/width.jsonl"
python3 "$b-session.py" > "$D/session.jsonl"
python3 "$b.py" --trees "$S" --pairs 6 --modes integration wired tuned pool > "$D/confirm.jsonl"
python3 "$b-recovery.py" > "$D/recovery.jsonl"
python3 "$b.py" --trees "$S" --pairs 6 --modes first previous best integration wired tuned > "$D/final.jsonl"
python3 "$b-load.py" --chain "$S" --count 128 > "$D/delivery-final.jsonl"
python3 "$b-report.py" "$D" > "$D/summary.csv"
python3 -m unittest -v performance.test_batch3_storage
python3 -m unittest -v performance.test_batch2_e_close performance.test_batch2_e_guard \
  performance.test_batch3_proxy performance.test_batch2_e_fresh performance.test_batch2_e_pair \
  stage_g.tests.test_scan stage_g.tests.test_admission stage_g.tests.test_stage_g \
  miniswe_adapter.test_batch2_b_budget_acceptance miniswe_adapter.test_batch2_b_send_once \
  miniswe_adapter.test_budget_crash_restart miniswe_adapter.test_budget_identity \
  miniswe_adapter.test_budget_unknown_outcomes
(cd "$S/wired" && python3 -m unittest -v performance.test_batch3_wiring stage_g.tests.test_stage_g \
  stage_g.tests.test_admission stage_g.tests.test_scan miniswe_adapter.test_budget_identity \
  miniswe_adapter.test_batch2_b_send_once)
```

仅重算已提交统计可执行 `python3 scripts/benchmark-batch3-performance-report.py | cmp - backend/performance/evidence/batch3/summary.csv`。脚本按完整矩阵校验样本数、配对次序、验收与固定证据，拒绝失败样本，不静默过滤。旧接线仅重放历史证据。若只评估最终接线，可以从一开始使用最终补丁，另存结果并注明版本。

# Batch 2 E 复现与接线

仅在隔离的 Linux 检出中运行。基线为 `dev/zhan-unified-batch1-e12c078` 的 `0f057e5533f7ca0a09e28d92e3fa2f5d429059e6`。统一总纲取自 `e12c078b413933845f2184e72abe654e821a6a87`。测试依赖 Python 3.12、Linux procfs、cgroup v2、Git、Rust 1.88、GNU stat 和 bash，无新增第三方包。运行器使用回环地址和仓库已有测试夹具，不能把地址改成真实上游。所有候选、预算测试账本和产物写入临时目录，未读取生产目录或调用付费服务。

## 构建和机器检查

在仓库根目录运行。需要保留基线 Git 对象，驱动用固定提交和 SHA-256 校验原扫描源码。不要用新版代码运行旧脚本后当成第一批结果。安装 Rust 后把 rustc、cargo 加入 PATH。

```sh
set -eu
export PYTHONPATH=backend PYTHONHASHSEED=0
out=$(mktemp -d)
export TMPDIR="$out"
mkdir -p "$out/build/backend"
cp -R shared "$out/build/"
for c in stage-e-json-rust core-rust runtime-rust genkernel-rust; do
  cp -R "backend/$c" "$out/build/backend/"
done
for c in core-rust runtime-rust genkernel-rust; do
  cargo build --offline --release --manifest-path "$out/build/backend/$c/Cargo.toml"
done
export CONSOLE_CORE_BIN="$out/build/backend/core-rust/target/release/console-core"
python3 scripts/context_compiler.py check
python3 -m unittest -v performance.test_batch2_e stage_g.tests.test_admission \
  stage_g.tests.test_scan stage_g.tests.test_stage_g stage_g.tests.test_stage_g_api
python3 scripts/l1_gate.py
python3 scripts/benchmark-batch2-e.py --pairs 1
```

首次隔离构建漏复制 shared/orca-artifact-word-ranges.json，补齐原版共享目录后三个 release 构建均成功，有既有未使用项警告。独立 Rust 差分探针最初闭包的借用生命周期未通过编译，改具名函数后通过。原有 Rust 模块、协议、依赖和构建配置均未改动。

## 重放历史输入与两轮候选

先复制当前脚本所在目录以外的空白输出路径。下例使用上一步的 out。第一轮扫描提交是 9ed2128，第二轮复用键名的提交是 68e9b73。用 git am 应用补丁后，按提交主题找到对应本地提交并设置 BATCH2_E_PRIOR。浅克隆需先取齐相关提交。

```sh
base=0f057e5533f7ca0a09e28d92e3fa2f5d429059e6
export BATCH2_E_PRIOR=${BATCH2_E_PRIOR:-9ed21288154fc8b017c21b5661875c50bca9f8d5}
git worktree add --detach "$out/base" "$base"
git worktree add --detach "$out/first" "$BATCH2_E_PRIOR"
(cd "$out/base" && python3 scripts/benchmark-batch1.py --pairs 3) > "$out/baseline.jsonl"
(
  cd "$out/first"
  for suite in matrix clean exact capture delta; do
    python3 scripts/benchmark-batch2-e.py --suite "$suite" --pairs 5 > "$out/$suite.jsonl"
  done
  python3 scripts/benchmark-batch2-e.py --suite large --pairs 3 > "$out/large.jsonl"
  python3 scripts/benchmark-batch2-e-profile.py > "$out/profile.jsonl"
  python3 scripts/benchmark-batch2-e-soak.py > "$out/soak.jsonl"
  python3 scripts/benchmark-batch2-e-diff.py > "$out/diff.jsonl"
  python3 scripts/benchmark-batch2-e-diff.py --memory-only > "$out/diff-memory.jsonl"
  for f in flow flow-timed; do
    python3 scripts/benchmark-batch2-e-flow.py > "$out/$f.jsonl"
  done
)
python3 scripts/benchmark-batch2-e.py --suite reuse > "$out/reuse.jsonl"
python3 scripts/benchmark-batch2-e-queue.py > "$out/queue.jsonl"
python3 scripts/benchmark-batch2-e.py --suite exact > "$out/final.jsonl"
python3 scripts/benchmark-batch2-e-flow.py > "$out/flow-final.jsonl"
python3 scripts/benchmark-batch2-e-report.py "$out"
git worktree remove "$out/first"
git worktree remove "$out/base"
```

省略报告脚本的目录参数会读取随附的 evidence，重新生成 summary.csv 和 queue.csv。第一轮的 flow 在加分段计时前运行，当前重放两次均含该计时。早期有不同套件在同机重叠运行，组内四种实现始终串行，数据用于筛选和看波动。最后的 final 和 flow-final 等队列退出后串行运行。脚本保留每次子进程的失败行并以非零退出。不要把失败轮删掉后继续算成功倍数。早期失败样本在 capture-pilot.jsonl，修正后的断言见 Measurement 测试。

## 接线与回退

- 当前唯一产品改动在 stage_g/scan.py。原有 controlledLocalScans 必须严格为真才走受控复用。关闭或缺省时每次直接 tree_hashes。原有 org_runner 的调用次序、审核输入、预算、HTTP 和前端均保持不变。
- 通用受控扫描用于本地独占、检查时静止、时间戳可信的工作副本。命中仍查询每条路径的设备、inode、大小、模式、纳秒 ctime 和 mtime，硬链接每次重读。哈希前后属性不同立即报错。文件系统若无法可靠反映改写，直接使用全量。终检不同会关闭复用并抛错，丢弃本次增量归属，重新从完整基线核对，不重放外部动作。
- performance/journal.py 留给有独占写入隔离层的集成者。只有受信宿主能持有实例。每个候选和代次新建一个，禁止跨根目录、任务、进程或并发写者共用。实际写入适配器包裹每次写入，不能转交施工者填报。仅限 Linux、本地普通文件、固定扁平目录和单链接。外部可写、mmap、远程同步、别名挂载或无法证明完整覆盖时不能启用。该模块自身不执行写入，不提供权限隔离。
- 初扫读取全部文件并登记目录身份。每次核对宿主记录、目录属性与内核修改和关闭事件。路径集合不符、通知缺失、格式异常、队列溢出、改名、拓扑变化或监视失效会关闭监听并改用独立全读，后续不再复用。初始有子目录、链接或排除项也直接全读。checkpoint 中读到变化则拒绝。snapshot_diff 只比较触及的键，覆盖失效时对两份完整清单运行原 diff_trees。退出时关闭描述符，验收前必须显式 verify。
- 双方同时漏记的越界写入无法由通知推断。独立终检查得到仍存在的改动，无法重建检查点间写入又恢复的瞬时历史。若有越界或丢失归属的迹象，停用增量、隔离候选并从已知干净副本重新核对，不签收旧归属。树摘要沿用原有 symlink 标记，不证明链接目标内容。
- Rust 探针仅支持基准生成的排序 ASCII 记录。没有服务、公共协议、常驻进程或运行时注册。队列也是离线容量实验，未给任何席位增加执行权。

示意接线中 host_write 代表已获授权且由唯一受信写入层实现的普通文件写入。所有返回值均须经过原有后续独审和验收。

```python
from performance.journal import JournalScans

with JournalScans(private_copy) as scans:
    before = scans.snapshot()
    with scans.writing(name):
        host_write(name, payload)
    after, changes = scans.snapshot_diff()
    verified = scans.verify()
```

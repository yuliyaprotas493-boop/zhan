# 短模块的 Linux 内存漏采

`f3560e1` 的树监控先遍历整张进程表，再按找到的 PID 读当前 RSS，两次检查间隔还要等待 10 毫秒。短命的 bwrap 内部程序可能已退出。本机复现了满足原测试条件的 Python 模块回执不超过 1000 KiB。未降低现有断言。

## 证据与边界

- 只给 Linux 的 bwrap 模块和命令增加一个短期观察线程。启动阶段至多四轮，每轮等待 2 毫秒后，在较新的至多 96 个候选进程中检查两层父子关系和命名空间内的 PID 1、2。父进程身份再次核对后持有目标的 procfs 文件描述符。最多 40 次读取该目标的 `VmHWM`，间隔 1 毫秒。每次调用独享观察值，父线程只在回收子进程前采纳。
- `peakTreeRssKb` 取原树 RSS 采样峰值与目标内核高水位的较大值。不同时间的峰值不相加。未改变沙箱、存活判定、超时、原树内存限制或回执字段。新观测只用于回执，超出限额后自行退出的短进程不能靠事后数据声称曾被杀死。
- `wait4` 等待 bwrap 外部 PID 未能可靠得到内部程序的峰值。一次 40 MiB 分配中，程序自报 46976 KiB，外层只报 9088 KiB。该版本 bwrap 的命名空间 init 可与外层监控相继退出。进程级累计子进程高水位也不能归属到单个并行任务。
- 仍是采样。调度延迟、极短程序、PID 回绕、进程表变化、procfs 权限或线程创建失败均可能导致漏采，原树监控仍运行。没有覆盖服务、内置函数或非 Linux 环境。不能保证捕获瞬时分配，也没有测得进程树精确同时峰值。

## 同机交错实测

四路并发，按原版、改后、改后、原版顺序，每批 48 次真实 bwrap Python 模块。每四份中三份无额外分配，一份申请 16 MiB 后立即释放。子进程退出前用 `getrusage(RUSAGE_SELF)` 报告自身峰值，没有等待或人工延长寿命。实测摘要如下。

|构建|普通模块 ≤1000 KiB / 72|普通低于自报 / 72|瞬时分配低于自报 / 24|96 次 CPU 核秒|墙钟秒|
|---|---:|---:|---:|---:|---:|
|debug 原版|8|44|22|16.62|5.20|
|debug 改后|0|5|14|17.42|5.33|
|release 原版|0|25|24|9.92|3.25|
|release 改后|0|2|11|10.22|3.42|

CPU 为测试驱动等待的所有子进程用户态与内核态时间增量，未用其内存数据。单轮观测增加约 4.8% 和 3.0%。共享机器和进程表规模会影响数字，不能推出固定开销。这个容器的 PID 1 未及时回收 bwrap 的孤儿 init，初期排查留下部分已退出的僵尸进程。正式对照只在独立测试驱动里启用 Linux 子收割器，批末回收本批孤儿。运行时不修改收割机制。

[默认并行测试](checks.log) 连续三次各 21 项通过。新增用例同时保持两个独立沙箱，待释放缓冲区后再读取各自高水位，用于检查串计。此控制实验不计入上方短模块数据。[debug](debug.jsonl) 和 [release](release.jsonl) 的每行是一批，样本字段依次为额外分配 MiB、自报 KiB、回执 KiB、进程耗时毫秒。

## 复算与重跑

仓库根目录执行 `python3 -B docs/batch3/round14-rss/probe.py` 可直接重算样本。重跑需本机 Linux、bwrap、Python 和离线 Rust 工具链。使用独立源码副本，避免改写已有产物。

```bash
set -euo pipefail
umask 077
d=docs/batch3/round14-rss
out=$(mktemp -d)
export TMPDIR="$out"
unset CARGO_TARGET_DIR
for rev in f3560e12cfb2bf4b0433fc039f57a14ab6787e6a HEAD
do
  mkdir "$out/$rev"
  git archive "$rev" backend/runtime-rust backend/stage-e-json-rust | tar -x -C "$out/$rev"
  manifest="$out/$rev/backend/runtime-rust/Cargo.toml"
  cargo build --offline -j1 --manifest-path "$manifest"
  cargo build --offline --release -j1 --manifest-path "$manifest"
done
for mode in debug release
do
  bin="backend/runtime-rust/target/$mode/gen-runtime"
  python3 -B "$d/probe.py" "$out/f3560e12cfb2bf4b0433fc039f57a14ab6787e6a/$bin" \
    "$out/HEAD/$bin" > "$out/$mode.jsonl"
done
cargo test --offline --manifest-path "$out/HEAD/backend/runtime-rust/Cargo.toml"
printf '%s\n' "$out"
```

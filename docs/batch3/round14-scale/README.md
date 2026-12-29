# Rust 核验区间独立复核与同负载复测

对 `3bd55e5` 的复核未发现阻断本机测量的问题。九个项目的 **496 个内置核验区间合计覆盖 13.466 秒**，占打开到待审测量时间 102.089 秒的 13.19%。至少两路同时在途 4.222 秒，四路同时在途共 125.070 毫秒。四工位峰值很短。剩余时间包含盘点、准入、派工、核验请求准备、持久化和结算等过程，本次没有分别归因。

## 同机两次观察

沿用[前次基线](../round13-scale/README.md)的原脚本、4 MiB 确定性样本和固定顺序。每个项目单独启动，直接调用 `open_project` 并提交“生成项目文件校验清单”。本轮加载合入 `23bdee0`、`28ca0a7` 和 `3bd55e5` 的私有源码 `3218c9d`。每档只测一次。共享机器、调度、缓存和软件版本均可能影响结果。32 文件反而多用 0.238 秒，其他档时间较短，两次总时长相差 9.540 秒。**不能据此认定性能改进或计时开销。**

|文件|项目|上次待审 秒|本次待审 秒|本次首回执 秒|内置峰值|至少一路 秒|至少两路 秒|峰值累计 毫秒|
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|16|1|2.846|2.727|0.779|4|0.295|0.146|8.272|
|32|1|6.044|6.281|0.737|3|0.785|0.281|80.572|
|64|1|17.076|13.616|1.215|4|1.977|0.533|30.287|
|128|2|27.870|25.677|1.132|4|3.405|1.067|18.695|
|256|4|57.792|53.788|1.075|4|7.004|2.196|67.816|

128 和 256 档明确拆为独立的 64 文件项目串行运行。单项目上限仍为 99。各项目四个核验工位、一个待执行汇总工位，共计划 505 单元，36 个不同执行工位，另 9 个汇总没有执行。496 份成功原始回执逐一核对摘要、输入和待审请求，496 笔结算，496 份仍待审。仅绑定冻结公钥。无模型调用、计费、签署、有效交付或用户签收。端到签收时间和单位交付成本未测。

|文件|回执到达 P50 / P95 秒|内置区间 P50 / P95 毫秒|CPU 核秒|树 RSS 采样峰值 MiB|进程采样峰值|
|---:|---:|---:|---:|---:|---:|
|16|1.260 / 2.115|31.416 / 49.547|3.74|68.77|4|
|32|2.726 / 4.824|32.623 / 55.239|8.51|68.45|4|
|64|5.762 / 10.267|36.111 / 76.385|17.84|65.23|4|
|128|10.399 / 22.146|34.902 / 56.115|34.46|76.81|5|
|256|24.366 / 48.790|35.506 / 60.196|72.64|80.92|5|

首回执指 Python 桥最早成功返回。时间从打开授权目录起，多项目累计各自的打开到待审时间，不含编译、进程启动、导入、样本生成或清理。分位按文件取最近秩。CPU 计宿主和已回收子进程的用户及内核时间。外部观察器每次采样后等待 25 毫秒，RSS 求和可能漏峰或重复计算共享页。两次均为同一 Linux x86_64 环境，4 核配额、16 GiB 内存上限。单独编译的三个 release 摘要、硬件与工具版本在[记录](raw.jsonl)首行。主核摘要相同，生成内核源码未改但二进制摘要有变，未假定逐字节同构。

## 时间证据边界

- 独立检查了 [builtin.rs](../../../backend/runtime-rust/src/runtime/builtin.rs)、[timing.rs](../../../backend/runtime-rust/src/runtime/timing.rs) 及回执生成和重放路径。新 `finishedAtMs` 在封装回执时采集，早于序列化和落盘。它是墙钟，未参与重叠计算。前置拒绝没有执行区间，重放保留原件和原时间。失败尝试即使有区间，也不算成功核验。
- 在冻结测量脚本结束、项目关闭后，另读原始回执，确认没有重放。用 Python 独立重算启动标识与命名空间摘要。496 份回执同一 `CLOCK_MONOTONIC` 和作用域，496 个不同进程号。四个纳秒戳均为十进制字符串，有序且在各自调用桥的时间范围内。以可信 Linux procfs 为前提。作用域摘要无法证明宿主身份。
- 只用 `[startedNs, endedNs)` 合并计时，等时边界不重计。记录 `spans` 以调用编号关联 `rows`，字段次序见首行。`originNs` 用于把相对的桥区间还原至同一时间轴。保留最小投影与原件摘要，未公开工作区路径，投影不能复原整份回执。
- [汇总表](summary.csv) 的 `unionNs` 为区间并集长度，`sumNs` 为逐条时长之和，全体为 18.650 秒。`measuredPeak` 是新区间实测峰值，`atPeakNs` 为处于该峰值的累计时长。该区间含文件读取、哈希及调度等待，不能推断同时占核。旧 `processDurationMs` 包括后续 RSS 统计，在表中保留为原有 `builtinP50Ms`、`builtinP95Ms` 和同口径宽区间的 `outerMin`、`outerMax`。新版内置区间分位另列 `innerP50Ms`、`innerP95Ms`，不能补推上一轮精确区间。

## 独立重算

仓库根目录运行，仅需 Python 标准库。可加 `--mode projects` 查看分项目结果。[检查摘录](checks.log) 包含 680 组区间对照、7 种异常材料拒绝、直接命令行复核与 6 项 Rust 计时测试。

```sh
d=docs/batch3/round14-scale
python3 -B "$d/compare.py" "$d/raw.jsonl" | diff -u "$d/summary.csv" -
python3 -B "$d/compare.py" "$d/raw.jsonl" --mode total
python3 -B "$d/audit.py" "$d/raw.jsonl"
```

## 重新测量

需已有 Rust 工具链、Python 3.12 和 psutil。仅写新建的私有临时目录，不复用其他构建产物或项目。

```bash
set -euo pipefail
umask 077
d=docs/batch3/round14-scale
out=$(mktemp -d)
src="$out/frozen"
mkdir "$src"
git archive 3218c9dcc93fc50723034797573a5d7cb3512d4c backend bots \
  shared/orca-artifact-word-ranges.json docs/batch2/ports.json \
  docs/batch3/round6/evidence/review/reviewer6.json | tar -x -C "$src"
unset CARGO_TARGET_DIR
export TMPDIR="$out"
for part in runtime genkernel core
do
  nice -n 5 cargo build --offline --release -j1 --manifest-path "$src/backend/$part-rust/Cargo.toml"
done
python3 -B "$d/measure.py" "$src" "$out/new.jsonl"
python3 -B "$d/compare.py" "$out/new.jsonl"
rt="$src/backend/runtime-rust"
python3 -B "$d/audit.py" "$out/new.jsonl" --runtime "$rt/target/release/gen-runtime"
cargo test --offline --release -j1 --manifest-path "$rt/Cargo.toml" --test timing -- --test-threads=1
cargo test --offline --release -j1 --manifest-path "$rt/Cargo.toml" --lib runtime::timing -- --test-threads=1
printf '%s\n' "$out"
```

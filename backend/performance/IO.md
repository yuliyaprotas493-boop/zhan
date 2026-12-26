# 绽 · 双副本、账本查询和持久化

**建议先接单遍双副本和会话连接，长账本重读场景再试用版本复用。** 相对上轮的事件唤醒及全量遍历版本，六席位双层链路配对提速 1.19 倍，加入版本复用为 1.22 倍。相对最初的轮询版本，直接配对得到 6.04 和 6.12 倍。系统级百倍尚未达到。局部热点中，已有 1024 条历史记录时连续查询 128 次，热循环提速 127.90 倍，算上构造和关闭为 68.33 倍。

[接线和回退](IO-WIRING.md) · [原始数据](evidence/io/) · [统计 CSV](evidence/io/summary.csv) · [上一轮关闭实验](CLOSE.md)

## 实验口径

本轮起点为 `7fbd03539578426be64846111267f2edd4855337`。没有改动产品入口、业务预算规则、编排、席位、验收和审查。隔离基准在独立子进程选择实现，未接入产品。Linux 6.18.64、Xeon Platinum 8573C、配额 4 核、可见 5 个逻辑 CPU、内存上限 16 GiB、overlayfs、CPython 3.12.14、SQLite 3.53.1。未在物理 4 核 8 GB 机器上验证。硬件首行中的 base 是原测量组件固化的首批扫描版本 0f057e5，本轮参照见 reference 字段。

- 每次重建 256 个 16 KiB 文件。六席位按依赖顺序执行，每个改写一个结果。共享负载由规划与审查走 2 次本地上游，双层负载再加 6 个席位各自经本地代理和共享代理转发，总计 8 次。两种负载分别计 240 和 960 个测试 token。每次真实执行 run_org、持久预算、6 次交接、13 次扫描与终检、宿主功能命令、安全检查、原审查门槛和产物校验。席位是确定性函数，上游与审查回复来自回环夹具。没有使用付费模型、真实用户数据、实际沙箱进程或真实跨家族独审。
- 交替并轮换顺序，每个样本独立启动解释器。组内输入与规范化结果相同。P50 是中位数，P95 取最近秩，每种方案不足 20 个样本时 P95 等于最大值。速度取每对旧耗时除以新耗时的中位数，故不一定等于两个 P50 相除。CPU 时间包含本进程线程，不含外部 bash 进程。RSS 取独立样本进程峰值的最大值。时间单位均为 ms。
- 核心时间 ms 从进入 run_org 至返回，含全部结算关闭。另记 with_audit_ms，增加逐笔回执与独立 SQLite 连接的完整性检查。process_ms 还含解释器、构造数据、夹具清理、模拟上游自身轮询关闭及输出。所有模式都要核对账本和产物，唤醒版还要通过关闭快照检查。旧轮询版没有关闭快照，仅用于已收齐回执的对照。所有附加检查都在核心计时外执行。
- 主对照 nested 和 shared 共 78/78 次通过。另有 32/32 次累计对照、48/48 次方案初筛、18/18 次分段计时。合计 176 次，0 个错误，1056 次交接，1228 笔共享调用结算，未决、额外线程、额外描述符均为 0。统计脚本验证上轮的两组固定 proof，候选版本都是 `cr-79a74dc6d8364f151a2a`，不要求时间、随机标识或临时目录相同。每笔调用仍核对角色、席位、租约、回执、金额字段及用量。价格未知保持空值。

## 六席位的真实代码路径

old 是上一轮的 walk，已包含事件唤醒和每次重新读取内容的全量遍历。session 只增加连接复用。plain 采用单遍双副本和会话连接。both 在 plain 上按数据版本复用只读汇总。括号内为组内配对最小和最大提速。

| 负载 | 方案 | 样本 | 核心 P50 | P95＝最大 | CPU P50 | 峰值 KiB | 配对提速 | 含核对 P50 | 子进程 P50 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 双层 | old | 12 | 836.28 | 1085.03 | 676.74 | 28128 | 1 | 863.56 | 1636.33 |
| 双层 | session | 12 | 740.76 | 801.04 | 612.13 | 27624 | 1.09 (0.91–1.56) | 777.33 | 1560.93 |
| 双层 | plain | 12 | 690.43 | 758.86 | 570.71 | 27608 | 1.19 (0.95–1.58) | 727.58 | 1472.93 |
| 双层 | both | 12 | 680.03 | 715.07 | 564.60 | 27580 | 1.22 (0.95–1.56) | 712.89 | 1495.79 |
| 共享 | old | 10 | 643.44 | 738.25 | 565.04 | 27512 | 1 | 649.40 | 1437.37 |
| 共享 | plain | 10 | 532.29 | 608.62 | 462.28 | 27236 | 1.22 (0.84–1.37) | 537.60 | 1324.43 |
| 共享 | both | 10 | 515.18 | 577.98 | 449.30 | 27132 | 1.24 (0.96–1.40) | 519.64 | 1316.60 |

双层每墙钟秒通过量由 1.227 提升到 1.473，每 CPU 秒从 1.518 提升到 1.776。按通过数除以该组时间之和计算。加上额外核对后，both 相对 old 配对提速 1.215 倍，整个子进程 1.082 倍。单独再加版本复用相对 plain 只有 1.022 倍，双层仅 8/12 对更快，共享 6/10 对更快。建议把缓存作为独立选项。

**累计收益单独重测。** chain.jsonl 中 legacy 是原轮询代理和原全量函数，仍使用已经完成的受控扫描优化。用同一次测试的 8 组四方对照，避免跨批次相乘。

| 双层模式 | P50 | P95＝最大 | 相对 legacy 配对提速 | 含核对提速 | 整个子进程提速 |
|---|---:|---:|---:|---:|---:|
| legacy | 4181.76 | 4267.71 | 1 | 1 | 1 |
| old | 860.84 | 942.59 | 4.86 | 4.70 | 3.01 |
| plain | 688.91 | 759.52 | 6.04 (5.62–7.25) | 5.79 | 3.36 |
| both | 690.92 | 842.11 | 6.12 (4.92–6.70) | 5.86 | 3.38 |

两种组合在累计对照中都比 old 快 8/8 次。both 仅在 4/8 对中快于 plain。6.12 倍是配对中位数，不能据此认定版本复用总会更快。

## 收益来自哪里

**工作区。** 保留两份独立完整副本，减少一次源遍历和一次小文件内容读取。每次读源从逻辑 8 MiB 降至 4 MiB，写入仍是 8 MiB。双层复制时长从 163.21 降到 146.14。显式 os.stat 从 9901 降至 8775，os.scandir 从 34 降至 33。Python 层计数不含 DirEntry.stat、隐式 fstat 等内部查询，也不等于内核调用总数。所有主样本仍有 3103 次 Path.read_bytes、49,548,661 字节。该计数不含副本流和 SQLite。进程实际 read_bytes 增量为零，属于热缓存条件。

**账本与持久化。** 每次 SQL 事务重新建连，会反复执行配置和语句准备，并在最后一个连接关闭时触发 WAL 收尾。会话版在同一实例内串行复用连接，保留 BEGIN IMMEDIATE、WAL 和 FULL，每笔预留、每笔结算仍各自提交。双层核心区建连从 103 降至 14，含 7 次排空后新连接核对，共享从 43 降至 2。关闭合计中位数由 9.18 升至 19.76，最后断开连接仍需处理 WAL，整链已经包含这笔成本。按每个函数累计时间另测 6 组，结果如下。

| 双层阶段 | old | plain | both |
|---|---:|---:|---:|
| 原账本汇总执行次数 | 58 | 58 | 28 |
| 汇总函数内累计耗时 | 64.82 | 10.56 | 8.31 |
| 14 次预留 | 57.16 | 18.34 | 16.57 |
| 14 次结算 | 50.91 | 12.85 | 14.87 |

both 仍收到 58 次查询，其中 30 次经版本检查返回副本。分段计时只包围原汇总函数，未计版本检测和命中返回，端到端计时包含全部开销。不同线程或嵌套函数的耗时不能直接相加。

**系统调用核实。** 每种模式额外追踪一次，包含启动和测试夹具。old 到 plain 的 openat 从 5654 到 5102，fcntl 从 3969 到 1791，pread64 从 1140 到 412，pwrite64 从 1643 到 805，fsync 从 234 到 122。用户态双写让 write 从 392 增至 904，sendfile 从 1024 到 0。全程 16 次组织状态保存和 31 次 Python 层显式同步不变。跟踪得到的是进程树合计，不能把差额精确归因于某条 SQL，跟踪耗时不进入主样本。

## 容量、退化和淘汰方案

每种目录或账本负载 6 组交替配对。load.jsonl 共 156 次、kernel.jsonl 共 108 次，全部通过。副本对照逐文件核对内容、大小、模式、修改时间和独立 inode。账本在临时目录用真实预留、结算生成种子，断开连接后复制。每次读取都验证独立期望值，完整结果逐组比对摘要，最后用原账本重开和 SQLite integrity_check 独立核对。

| 历史笔数 | 128 次查询方式 | 原版 P50 | 仅复用连接 | 连接加版本 | 热循环配对提速 | 含建连关闭提速 |
|---:|---|---:|---:|---:|---:|---:|
| 1 | 只读 | 72.90 | 3.22 | 0.72 | 99.00 | 55.55 |
| 128 | 只读 | 139.03 | 8.41 | 1.20 | 115.71 | 62.97 |
| 1024 | 只读 | 118.30 | 23.06 | 0.94 | 127.90 | 68.33 |
| 1 | 混合 | 186.79 | 16.25 | 14.92 | 12.16 | 10.38 |
| 128 | 混合 | 200.84 | 20.72 | 14.01 | 13.89 | 12.32 |
| 1024 | 混合 | 161.32 | 32.76 | 11.11 | 14.53 | 13.00 |

只读组复用 127/128 次，含一次冷查询。混合组每 16 次查询前执行一次预留和一次结算，共 16 次写提交，复用 120/128 次。1024 笔混合组新方案的单次快照 P50、P95、最大值为 4.15、197.74、384.95 微秒，仍有未命中的长尾。每种模式共 768 个查询时间。关闭前 WAL 大小中位数为 243112 字节。进程 /proc/self/io 的 write_bytes 中位数从 7092224 降至 344064 字节，此口径计入建连和关闭，不等同于存储设备写放大测量。容量实验共用一个测量进程，process_peak_kib 是累计峰值。

- 16 个 1 KiB 文件、256 个 16 KiB 文件、1024 个 4 KiB 文件，单遍双写配对提速分别为 1.30、1.16、1.31 倍。8 个 2 MiB 文件仅 0.75 倍。追加六档内核传输对照，同一大文件负载单遍双写仅 0.54 倍，sendfile 路径 1.00 倍。2 个 8 MiB 文件的 sendfile 路径 0.97 倍。大文件优先保留原版，避免在所有目录无条件启用单读双写。
- 将 GenOrg 整份状态预编码再同步写入，维持状态和事件字节、锁与同步边界。初筛 old 到 encode 的状态保存 P50 从 36.69 升至 41.83，整链配对仅 0.99 倍。预编码增加一次性分配和临时文件管理成本，淘汰，仅保留复现实验。另有 Python 3.13.5 的两组预试，同时改变了 SQLite 版本，未据此建议升级。
- 双层 both 还需复制 146.14、排除席位关闭的执行 250.89、验收 102.48、审查 63.73、收尾 34.92、关闭 19.76。其余初始化与规划等中位数 57.80。要相对 legacy 达到百倍需约 41.82 ms 完成全链，仅当前独立验收已超过此值。后续值得在支持原生写时复制的介质复测，以及剖析不共享验收证据前提下的文件遍历成本。本轮没有缓存审批依据、裁剪事件、合并结算、推迟提交或调低同步级别。

## 正确性和保留的失败

- [最终专项](evidence/io/io-final.log) 13/13。新旧连接并发、跨进程修改、限额收紧、冲突、读取期间发生提交、写事务回滚、文件替换、描述符、短写和部分文件失败均覆盖。额外子进程分别在提交前、预留后、未知结算后和已知结算后强制退出。用原账本恢复两次，并检查迟到重复回执。进程退出不能模拟断电或损坏介质。
- [隔离接线回归](evidence/io/wired.log) 两种账本各 46/46。测试进程内替换构造点，既有测试自行启动的子进程按其原代码执行。两套重复用例不当作 92 项独立覆盖。
- [综合首次](evidence/io/tests.log) 106/107，[增加内核路径用例后复跑](evidence/io/recheck.log) 107/108。两次都是原 HTTP 超大请求测试发出 1,000,001 字节时遇到 Broken pipe。[同机交替复核](evidence/io/api-pairs.log) 中，干净 7fbd035 与本轮目录各 3 次，双方均 2 次同处失败。未修改服务、测试或放宽断言。此前的[基线记录](evidence/close/api-base.log)也有相同现象。强杀、超时夹具的上游断管及既有子进程测试的管道警告原样保留。
- screen、nested、shared、phases、chain 和两组容量实验均保留每次结果，汇总遇到失败、缺失配对、资源残留、错账或 proof 不同即停止。预跑、重复测试、strace 和上轮重放另存，不混算。机器存在调度与缓存波动，初筛尾部和内核传输对照期间同机有回归测试，链路主对照按组串行。结果不能外推到真实模型网络延迟。

## 复现

仓库根目录运行。需要完整历史、Linux procfs、cgroup v2、Python 3.12、Rust 1.88、GNU stat、bash、grep，系统调用跟踪另需 strace。先按 [REPRODUCE.md](REPRODUCE.md) 在外部目录构建并导出 CONSOLE_CORE_BIN。所有输入来自临时夹具，系统代理应绕过回环地址。硬件记录用 rustc --version，本轮没有新增 Rust 依赖。

```sh
set -eu
export PYTHONPATH=backend PYTHONHASHSEED=0
out=$(mktemp -d)
export TMPDIR="$out"
python3 -m compileall -q backend/performance scripts/benchmark-batch2-e-io*.py
bench=scripts/benchmark-batch2-e-io.py
python3 scripts/benchmark-batch2-e-close.py --nested --modes walk --phases --pairs 5 > "$out/replay.jsonl"
python3 "$bench" --pairs 6 --modes old pair session version encode plain both all > "$out/screen.jsonl"
python3 "$bench" --pairs 12 --modes old session plain both > "$out/nested.jsonl"
python3 "$bench" --shared --pairs 10 --modes old plain both > "$out/shared.jsonl"
python3 "$bench" --pairs 6 --phases --modes old plain both > "$out/phases.jsonl"
python3 "$bench" --pairs 8 --modes legacy old plain both > "$out/chain.jsonl"
python3 scripts/benchmark-batch2-e-io-load.py > "$out/load.jsonl"
python3 scripts/benchmark-batch2-e-io-load.py --kernel > "$out/kernel.jsonl"
python3 scripts/benchmark-batch2-e-io-report.py "$out" > "$out/summary.csv"
for m in old plain both
do
  strace -qq -f -c -e trace=openat,close,newfstatat,statx,fcntl,fsync,fdatasync,sendfile,pread64,pwrite64,read,write,unlink,rename \
    -o "$out/$m.strace" python3 "$bench" --child "$m" > "$out/$m-traced.jsonl"
done
python3 -m performance.test_batch2_e_io_wired
python3 -m unittest -v performance.test_batch2_e performance.test_batch2_e_close \
  performance.test_batch2_e_fresh performance.test_batch2_e_guard performance.test_batch2_e_session \
  performance.test_batch2_e_pair stage_g.tests.test_admission stage_g.tests.test_scan \
  stage_g.tests.test_stage_g stage_g.tests.test_stage_g_api miniswe_adapter.test_budget_identity \
  miniswe_adapter.test_budget_crash_restart miniswe_adapter.test_budget_unknown_outcomes
```

省略统计脚本的目录参数会读取本仓库附带的 evidence/io。单独复现间歇失败可在两个检出中分别执行 `PYTHONPATH=backend python3 -m unittest -v stage_g.tests.test_stage_g_api.StageGApiStability.test_post_rejects_invalid_json_oversized_and_missing_fields`。不使用生产配置或数据。

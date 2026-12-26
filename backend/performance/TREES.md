# 绽 · 六席位实体写入、独立验收和组织状态

**建议先接入两个独立遍历器，继续用上一轮的单遍双副本和原状态存储。** 单独保留的 20 组复核中，六席位双层链路核心 P50 由原轮询版 4156.04 ms、上一轮 685.38 ms 降到 599.11 ms。逐组配对累计 **6.96 倍**，相对上一轮 **1.165 倍**，其中 15/20 组更快。算入额外独立复核为累计 5.83 倍，算入启动、建夹具和清理整个子进程为 3.56 倍。未达到系统级百倍。

[接线和回退](TREES-WIRING.md) · [原始数据](evidence/trees/) · [可重算 CSV](evidence/trees/summary.csv) · [上一轮 6.12 倍](IO.md)

## 六席位复核

对照基于 `03a555c866df2d79103f3ae130e3667b634f5ae6`。legacy 与上一轮 6.12 倍的分母相同，使用旧轮询和旧全量函数，仍有此前完成的受控扫描优化。prior 是上一轮 both，含事件唤醒排空、单遍双写、会话账本和经版本检查的快照复用。walks 在 prior 上增加宿主独立遍历及终检与审查材料的独立全读。三者都使用相同合成任务和原有业务门槛。

[confirm.jsonl](evidence/trees/confirm.jsonl) 有 20 组三方轮换正逆序对照，60/60 通过。除另有说明时间均为毫秒，每次启动单独的 Python 子进程。核心从调用 run_org 到返回，包含工作区复制、规划、六席位写入和交接、宿主命令与安全检查、审查、产物核验、结算和关闭。

| 模式 | 核心 P50 | P95 | 最大 | CPU P50 | 峰值 KiB | 含附加核对 P50 | 整进程 P50 |
|---|---:|---:|---:|---:|---:|---:|---:|
| legacy | 4156.04 | 4241.75 | 4299.90 | 719.47 | 28432 | 4274.69 | 5007.91 |
| prior | 685.38 | 763.24 | 795.54 | 564.04 | 27924 | 819.13 | 1498.11 |
| walks | 599.11 | 698.12 | 751.47 | 479.10 | 27920 | 738.33 | 1409.85 |

| 分子与分母 | 核心配对中位数 | 最小至最大 | 胜出 | 含附加核对配对 | 整进程配对 |
|---|---:|---:|---:|---:|---:|
| legacy / prior | 6.006 | 5.17–8.11 | 20/20 | 5.183 | 3.336 |
| legacy / walks | 6.962 | 5.54–9.81 | 20/20 | 5.825 | 3.564 |
| prior / walks | 1.165 | 0.77–1.60 | 15/20 | 1.135 | 1.072 |

- 每组先用参照时间除以同组方案时间，再取中位数。没有把历史 6.12 与本轮增益相乘。同场复测 prior 为 6.006 倍，另一次 12 组为 6.425 倍，可见小样本波动。P95 采用最近秩，少于 20 组时与最大值相同。CPU 是 run_org 的进程时间，含线程，不含派生 bash 的 CPU。峰值为该组最高 ru_maxrss，采样在夹具清理前。
- 每墙钟秒验收通过量依次为 0.241、1.506、1.726，每 CPU 秒为 1.409、1.839、2.191，均按通过数除以累计核心耗时计算。整进程每秒为 0.200、0.686、0.722。含核对口径增加关闭后的逐笔账目、独立只读 SQLite、原宿主闸门、原候选版本、原两棵树与状态文件复核。整进程还含解释器、合成源、回环上游自身的轮询关闭及文件清理。
- 各组均为真实执行的本地代码路径。每份输入有 256 个 16 KiB 文件，六个工位依次各改一个。上游、规划和审查回复由回环夹具提供，席位为确定性函数，真实调用本地代理和账本，真实执行 bash 功能命令及原审查规则。双层组为共享代理加 6 个工位代理，8 次共享调用、960 测试 token。共享组仅规划与审查走代理，2 次、240 测试 token。未调用付费模型，未用用户数据、实际席位沙箱或真实跨家族模型独审。不能外推到线上模型延迟。
- 机器为 Intel Xeon Platinum 8573C，Linux 6.18.64，cgroup 配额 4 核，可见 5 个逻辑 CPU，内存上限 16 GiB，overlayfs，CPython 3.12.14，SQLite 3.53.1，Rust 1.88。未在物理 8 GB 机器复核。硬件头部 base 是扫描基线 0f057e5，本轮 reference 为 03a555c。冷启动指新解释器，未清空系统页缓存。confirm 的 read_bytes 均为零，共享组仅一个样本有非零磁盘读，组内合计 32768 字节。

## 收益来源与剩余瓶颈

[5 次重放](evidence/trees/replay.jsonl) 的上一轮组合 P50 为 705.58，其中复制 154.81，三个终检与审查材料全读合计 80.12，宿主两次版本 45.45，大小安全 35.69。旧版 rglob 通常先找文件再枚举子目录，每个文件还要构造路径、求相对路径、检查类型与链接并排序。新遍历器先按目录项类型和各自排除集过滤，按组件顺序处理，在需要时才构造 Path。宿主版本分块读取并核对 EOF。终检与审查用另一份无状态实现。保留每个独立取证点，避免复用功能命令之前的候选或工位缓存。

| 20 组核心阶段 P50 | prior | walks | 配对提速 | 更快 |
|---|---:|---:|---:|---:|
| 双副本 | 137.99 | 153.13 | 0.97 | 9/20 |
| 13 次扫描含终检 | 55.12 | 39.47 | 1.43 | 19/20 |
| 宿主验收 | 105.19 | 49.05 | 2.10 | 20/20 |
| 审查 | 65.44 | 35.97 | 1.85 | 19/20 |
| 组织保存 | 36.85 | 37.59 | 1.02 | 11/20 |
| 收尾 | 35.40 | 35.07 | 1.01 | 10/20 |

- [另测 6 组函数计时](evidence/trees/phases.jsonl)。stage_g.scan 的三次全量核算从 73.07 到 23.76，配对 2.67 倍。宿主两次独立版本从 50.90 到 18.09，配对 2.58 倍。原大小安全闸门从 40.73 到 15.95，配对 2.78 倍。三项均 6/6 更快。功能命令为 20.76 与 19.50。分段样本有明显长尾，walks 最大 1466.90。分段包括嵌套时间，不能把各项相加。
- confirm 每次 Python 显式 os.stat 查询从 8775 到 5182，os.scandir 从 33 到 26。两种方案各读取 3103 份内容、49,548,661 字节，计入 Path.read_bytes 和新增直接读取，副本读流、文本读取、数据库及追加的原树检查另计。计数覆盖夹具内部分核对代码，不代表物理读。主数据中额外原树检查临时移除计数钩子。
- [prior](evidence/trees/prior.strace)、[walks](evidence/trees/walks.strace) 和 [full](evidence/trees/full.strace) 各跟踪一次完整子进程。prior 到 walks，getdents64 从 213 到 199，fstat 从 10887 到 10368，openat 从 6415 到 6408，read 均为 10050，三者 fsync 均为 122。只跟踪所列系统调用，进程树含夹具和核对，不能将显式 Python 计数直接等同于内核调用量。跟踪耗时不进入配对数据。
- walks 仍需执行六席位工作约 235.92（扣除席位代理关闭，含扫描），所有代理关闭合计 18.52，复制 153.13。相对 legacy 中位数，百倍的时间预算仅 41.56。仅两棵树的新文件创建已超过它。继续优化应在支持写时复制和低元数据成本的真实卷上测量，并检查六席位逐笔持久工作。不能通过删副本、迟结算或复用审批证据达到目标。

## 取舍依据

先做 [6 组初筛](evidence/trees/screen.jsonl)，再做 [12 组六方双层对照](evidence/trees/chain.jsonl) 和 [10 组共享对照](evidence/trees/shared.jsonl)。选定 walks 后另测上述 20 组，单独报告。fd 是文件描述符双写，range 是两次内核传输，host 与 review 是单独替换的两个遍历器，native 仅改变组织状态编码。下表均在各自同一批次内配对。

| 实现 | 双层 P50 | 双层 P95＝最大 | 双层相对 legacy | 共享 P50 | 共享 P95＝最大 | 共享相对 prior |
|---|---:|---:|---:|---:|---:|---:|
| legacy | 4115.72 | 4232.37 | 1 | — | — | — |
| prior | 658.87 | 805.29 | 6.425 | 559.75 | 756.99 | 1 |
| walks | 617.01 | 664.84 | 6.775 | 453.08 | 536.21 | 1.277 |
| formatted，walks 加 native | 602.81 | 831.13 | 6.902 | 440.59 | 483.75 | 1.257 |
| python，walks 加 fd | 590.94 | 689.49 | 6.957 | 461.56 | 524.36 | 1.181 |
| full，walks 加 fd 和 native | 593.53 | 695.39 | 6.999 | 454.93 | 891.30 | 1.210 |

- 双层 full 对 legacy 配对范围为 5.73–9.50 倍，含核对为 5.82 倍，整个子进程 3.53 倍。full 相对 walks 配对仅 0.999 倍，胜出 6/12 次。单独再加 fd 为 0.985 倍，再加 native 为 0.979 倍。full 的共享组最大为 891.30，无法证明增加两条实现的维护成本值得。推荐方案不要求部署 Rust 动态库。共享 walks 比 prior 快 8/10 次，范围 0.89–1.63 倍。
- [常驻进程](evidence/trees/resident.jsonl) 6 组共 24 次，复用解释器，每次新建目录、代理、账本并完整关闭。prior 到 walks 核心 P50 658.29 到 517.23，配对 1.29 倍。含夹具的 resident_ms 为 1186.34 与 1084.34。累计峰值 32108 KiB。此组加了写入诊断，单次运行次序、缓存和启动口径与主组不同，不用跨组相除估算长期驻留收益，未做长期内存浸泡测试。

### 工作区实体写入

在同一卷用 FICLONE 探测得到 errno 95。没有采用硬链接或削减输入内容。两份新副本合计逻辑写入 8 MiB，每次保持独立 inode。单读双写的源读取 4 MiB，内核 range 模式读取 8 MiB。以 /proc/self/io 记进程记账量，不等于设备落盘字节。

- [布局诊断](evidence/trees/layout.jsonl) 给原单遍双写的系统调用分别计时。相同 256 份 16 KiB 内容，平铺与分到 8 个子目录的 P50 为 139.75、137.97。512 次独立文件创建占 114.80、109.44，读取占 1.66、1.72，写入占 4.91、4.79。此处刻意变化文件路径，仅用于解释瓶颈，不能将改布局当成同输出加速。
- [写入器完整链路](evidence/trees/writer.jsonl) 每种 6 次，固定两处遍历和 Rust 编码。原双写、新单线程、2 线程、4 线程的复制 P50 分别 132.81、134.29、138.66、154.21。仅复制阶段系统 CPU 126.52、127.24、221.04、421.02。整链 CPU 459.56、454.24、592.11、808.52。4 线程自愿切换中位数 331，原双写为 0。淘汰并行。串行两种方案的 write_bytes 中位数均为 8388608。fd 把 514 次路径 listxattr 减至 257 次 flistxattr，未降低文件创建数量。
- [单独复制](evidence/trees/copy.jsonl) 每种 6 次。16×1 KiB、256×16 KiB、1024×4 KiB、8×2 MiB 的 fd 相对 prior 配对分别 2.07、1.27、1.06、0.97 倍。256 文件组 P50 分别为 prior 22.80、fd 19.39、range 22.12。8 个大文件 P50 为 18.03、19.66、29.50，range 配对中位数却为 1.15，范围 0.31–1.36，波动大。该实验复用同一个源树，目标是临时目录的直接子目录，计时与整链或布局实验的新建源和嵌套目标不等价。相同大小的分目录布局实验仍很慢，无法仅凭目录分布解释跨实验差距，选型依据是整链。
- 路径深、ACL 或扩展属性能力不兼容、源频繁变化、网络卷和文件系统特性不同都可能退化。保留无损失败退出和原路径选择。新写入器还需承担每级目录的文件描述符和清理成本。

### 状态持久化

[36 次专项](evidence/trees/state.jsonl) 每种文档 6 对。相同锁、读入、16 次状态写、15 次事件写、替换顺序及 31 次显式同步。计时包含锁内读改写、开关锁与同步。每一检查点另用独立的预生成状态和日志做逐字节比较。原编码是流式 json.dump，候选是 CPython 紧凑编码加隔离 Rust 空白展开。

| 合成记录 | 末次状态字节 | 原版 P50 | 候选 P50 | 配对提速 | 胜出 |
|---|---:|---:|---:|---:|---:|
| 32 | 4603 | 34.19 | 35.30 | 0.97 | 3/6 |
| 256 | 34327 | 52.56 | 42.46 | 1.26 | 6/6 |
| 2000 | 267279 | 198.48 | 118.53 | 1.72 | 6/6 |

大文档 CPU P50 从 176.30 到 98.42，配对 1.81 倍。两端 wchar 都是 4277060。小文档主要成本在同步，原版单组 fsync 合计 P50 为 21.65。大文档实验仅支持大状态单独试用，不能把合成记录条数直接当作产品启用阈值。Rust 编译、FFI、临时缓冲及字节兼容验证的代价见接线说明。

## 正确性及失败记录

- 统计脚本纳入 7 个六席位组共 308/308 次通过，1848 次交接，2164 笔共享调用结算，错误率 0%，未决、额外线程和额外描述符均为零。另有 120/120 个容量与布局样本。预跑、上轮重放和 strace 单次样本未混入统计。共享与双层分别核对上轮固定 proof 和同一候选 `cr-79a74dc6d8364f151a2a`，随机目录、组织 ID 和时间未强求一致。
- 每次核对 6 个工位结果、原始回执身份和金额、各独立账本的 WAL 与 integrity_check、原版全量目录和安全闸门、两棵树的全部预期摘要、状态原始格式、最终状态版本 16、6 个完成工位及连续的 15 个事件。双层的局部和共享回执均需一致，未知价格保持空值。原轮询对照没有排空快照，其他模式额外验证排空。没有缓存审批、跳过重读、降同步或重放不明确的请求。
- [专项](evidence/trees/trees-final.log) 13/13，包含目录和后缀排除差异、链接、改名删除、原限额、功能命令同大小改写并恢复 mtime、安全闸门之后改写、伪造缓存、短读写、并行异常清理、扩展属性、500 组 JSON 向量、原子替换和两个同步点失败。初版限额夹具漏填 bytes，原闸门抛 KeyError，[首次失败](evidence/trees/fixture-error.log) 与 [补齐夹具后结果](evidence/trees/trees-test.log) 均保留。Rust 单测 1/1。
- [隔离接线](evidence/trees/wired.log) 46/46，替换进程内宿主和终检绑定、状态格式化和上一轮账本接点。原测试新开的进程使用各自原代码。110 次状态格式化，0 次回退。强杀、超时和断管测试的回环错误以及既有子进程测试的管道警告保留。原协议的状态替换和事件追加存在跨文件中断窗口，不声称完成断电验证。
- [综合回归](evidence/trees/tests.log) 120/121。既有 StageGApiStability.test_post_rejects_invalid_json_oversized_and_missing_fields 在客户端发送 1,000,001 字节时遇到 Broken pipe。[同机另做 6 对交替复测](evidence/trees/api-pairs.log)，干净的 03a555c 有 4/6 次同处失败，本目录有 2/6 次。两边均间歇失败。该接口、测试和验收标准未修改，此项仍未解决。复核命令为在两个检出中交替执行 `PYTHONPATH=backend python3 -m unittest -v stage_g.tests.test_stage_g_api.StageGApiStability.test_post_rejects_invalid_json_oversized_and_missing_fields`。
## 复现

完整 Git 检出，保留 0f057e5 基线对象。Linux procfs、cgroup v2、GNU stat、grep、bash、Python 3.12、rustc 1.88、strace。按 [REPRODUCE.md](REPRODUCE.md) 在外部目录构建并导出 CONSOLE_CORE_BIN。仅用临时合成输入及回环服务，代理需绕过本机。以下为仓库根目录命令。独立保存所有返回码和输出，测试失败时保留首次样本。

```sh
export PYTHONPATH=backend PYTHONHASHSEED=0
out=$(mktemp -d)
export TMPDIR="$out"
lib="$out/libzhan_indent.so"
bench=scripts/benchmark-batch2-e-trees.py
python3 -m compileall -q backend/performance scripts/benchmark-batch2-e-trees*.py
rustc --edition=2021 -O --crate-type cdylib backend/performance/indent.rs -o "$lib"
rustc --edition=2021 --test backend/performance/indent.rs -o "$out/indent-test"
"$out/indent-test"
python3 scripts/benchmark-batch2-e-io.py --modes both --phases --pairs 5 > "$out/replay.jsonl"
python3 scripts/benchmark-batch2-e-trees-copy.py > "$out/copy.jsonl"
python3 "$bench" --library "$lib" --pairs 1 --phases --modes prior full > "$out/pilot.jsonl"
python3 "$bench" --library "$lib" --pairs 6 --modes prior fd range host review native walks python full > "$out/screen.jsonl"
python3 "$bench" --library "$lib" --pairs 12 --modes legacy prior walks formatted python full > "$out/chain.jsonl"
python3 "$bench" --library "$lib" --shared --pairs 10 --modes prior walks formatted python full > "$out/shared.jsonl"
python3 "$bench" --library "$lib" --phases --pairs 6 --modes prior walks formatted full > "$out/phases.jsonl"
python3 "$bench" --library "$lib" --diagnose --pairs 6 --modes formatted full duo quad > "$out/writer.jsonl"
python3 "$bench" --library "$lib" --diagnose --resident --pairs 6 --modes prior walks formatted full > "$out/resident.jsonl"
python3 scripts/benchmark-batch2-e-trees-state.py --library "$lib" > "$out/state.jsonl"
for m in prior walks full
do
  strace -qq -f -c -e trace=openat,close,newfstatat,fstat,statx,getdents64,fcntl,fsync,fdatasync,sendfile,pread64,pwrite64,read,write,unlink,rename,utimensat,chmod,fchmod,listxattr,flistxattr \
    -o "$out/$m.strace" python3 "$bench" --library "$lib" --child "$m" > "$out/$m-traced.jsonl"
done
python3 scripts/benchmark-batch2-e-trees-layout.py > "$out/layout.jsonl"
python3 "$bench" --pairs 20 --modes legacy prior walks > "$out/confirm.jsonl"
python3 scripts/benchmark-batch2-e-trees-report.py "$out" > "$out/summary.csv"
python3 -m unittest -v performance.test_batch2_e_trees
python3 -m performance.test_batch2_e_trees_wired "$lib"
python3 -m unittest -v performance.test_batch2_e performance.test_batch2_e_close \
  performance.test_batch2_e_fresh performance.test_batch2_e_guard performance.test_batch2_e_session \
  performance.test_batch2_e_pair performance.test_batch2_e_trees stage_g.tests.test_admission \
  stage_g.tests.test_scan stage_g.tests.test_stage_g stage_g.tests.test_stage_g_api \
  miniswe_adapter.test_budget_identity miniswe_adapter.test_budget_crash_restart \
  miniswe_adapter.test_budget_unknown_outcomes
```

仅复核附带证据时运行 `python3 scripts/benchmark-batch2-e-trees-report.py | cmp - backend/performance/evidence/trees/summary.csv`。统计脚本强制检查全部主组的轮换位置、样本数、验收结果、固定 proof、版本、读取量、同步次数、事件数、预算及资源回收。试跑、旧版重放和 strace 单样本单独存放。新脚本的后续诊断参数在早期批次未使用，早期头部省略的 diagnose 和 resident 按 false 读取。

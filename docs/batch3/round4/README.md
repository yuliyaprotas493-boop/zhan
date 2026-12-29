# 第三批第四轮 · 交付前核账与冷恢复

本地 integration/b3-r4 从 46b6943 开始。两次复查远端 16 个头，均与 ../integration/heads.txt 一致。cb2b3fd、41969aa、2344bed、bedae9a 均已在本地集成祖先链。默认关闭 liveDispatch，未改 UI、公共 v1 契约或历史冻结样本。

## 裁决与变化

两项均采纳。保留 2299e66 的工位单事务复核及 4711ffc 的交付前排空与核账。旧补丁不再重复套用。独立复核为同家族离线复核，不能代替真实产品独审。

- 总集成 0ff914c。新增故障注入覆盖代理处理异常与摘要读取失败。旧版虽然抛错，磁盘 org.json 却缺少 passed，且可能重复收尾，见 red.log。现在只走一次收尾，无法形成可信预算摘要时保存 error、passed=false、需核账并继续抛出异常。已取得的未结摘要保留，未结仍不得通过。未解决断电或状态盘本身无法写入。
- 独审 65f8f66。真实 Python 子进程提交后退出，换进程冷接手，核对暂停、无漂移、原件、尝试次数、内核及组织文件摘要、当前 Git 来源和缺失列表。原有 7709819 历史断言未改，远端仍无该分支。新增测试不替代历史断言。
- 集成 ac10ee9。联合测试在 0ff914c 对应源码执行，新增独审用例合入后运行验收。joint.log 同一解释器 GenOrg、Orca 预算、Stage G 及 API 共 67/67，包含 Rust 预算 10/10。perf.log 性能套件 75/75。accept.log 独立验收 19 通过、2 历史跳过。三组共 161 通过、2 跳过。没有把未复跑的历史失败算作通过。

## 复现与回退

使用 ../integration 中相同 release 构建和临时账本，仓库根运行。

```sh
export PYTHONPATH="$PWD/backend" CONSOLE_CORE_BIN="$PWD/backend/core-rust/target/release/console-core"
export STAGE_E_MODEL_ALLOW_PAID=0 STAGE_E_MODEL_ROUTE_FILE='' GENAI_SPANS_DB="$(mktemp -d)/spans.db"
PYTHONPATH="$PYTHONPATH:$PWD/backend/orca" python -m unittest -v genorg.test_organization docs.batch3.test_station_proposal orca.test_batch2_b_budget_bridge stage_g.tests.test_finish_recovery stage_g.tests.test_admission stage_g.tests.test_scan stage_g.tests.test_stage_g stage_g.tests.test_stage_g_api
python -m unittest discover -s backend/performance -t backend -v
python -m unittest discover -s tests/batch3_acceptance -v
python docs/batch3/round4/compare.py /opt/zhan-history/site-02 .
```

基线工作树检出 46b6943。回退先停止新派发、排空并核实未结账目，保留所有工作目录及账本。可在隔离树复现 46b6943，回退本轮会失去排空异常的显式拒绝记录。下一步继续验证强制中断、状态盘异常和跨单依赖恢复。

## 六席位复测

两版都启用 wired，真实本机代理、文件与账本，外部模型和审核为离线夹具。每版中位数，不能与 212f765 的未接线基线混算。first.jsonl 五对首测与其他测试部分重叠。整链 610.46 → 675.86 ms，含核对 737.67 → 791.49 ms。

quiet.jsonl 在其他测试结束后独立跑十对，整链 614.15 → 621.68 ms（慢 1.23%），含核对 724.71 → 737.95 ms（慢 1.83%），收尾 63.685 → 63.257 ms。20 次均通过离线检查、同一证据摘要、零待结。两版耗时分布重叠，未证明稳定提速。旧脚本的 close 字段仅记录最后一次调用，旧版重入收尾时会覆盖首次排空数据，不能用该字段单独比较。

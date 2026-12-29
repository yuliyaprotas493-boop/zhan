# 第十四轮 · 内置能力执行区间

基于 `cbb7509`。本次保留 `gen-runtime/1` 和既有授权、状态码、时长及落盘逻辑。只改 Rust 回执计时，Python 仍从原回执取证。未签署独立验收。

## 读回执

- 旧 `finishedAtMs` 在创建回执时就赋值，不能表示完成。新回执在 `ReceiptBuilder::finish` 完成状态和字段时采集 Unix 毫秒，早于序列化与落盘，不保证单调。重放保留旧值，不给旧数据补时间。CLI 解析失败和单查未完成标记保持原有简短响应。
- 可选 `builtinTiming` 只描述内置函数调用。每个时间是十进制纳秒字符串，避免浮点和 JavaScript 数字舍入。按整数读取，不和墙钟相减。现有 `durationMs` 和 `processDurationMs` 范围及精度不同，不用来倒推精确边界。
- `receivedNs` 在调用入口创建回执时采集。准备包括授权、资源接纳和参数处理。`startedNs`、`endedNs` 紧贴内置逻辑，包含文件读写及调度等待，排除后续 RSS 采样、清理和熔断记录。`finishedNs` 在封装回执时采集。校验四者非递减。
- 前置拒绝、结果未知、非内置载体及采集不全均不加该对象。进入内置逻辑后因参数、路径或读取失败而返回的区间只表示尝试。只用已核原件、成功、未重放、不同调用且不同 `runtimePid` 的记录推断跨进程重叠。回执摘要和候选校验仍绑定原始字节，执行桥的精简摘要不扩展。
- 必须确认两个 `clock` 都为 `CLOCK_MONOTONIC`，`scope` 完全相等，且属于同机同次启动的可信运行。区间取半开，交集纳秒数为 `max(0, min(end1,end2) - max(start1,start2))`。它反映执行时段相交，不能证明同时占核、加速或吞吐提升。

## 支持范围

Linux LP64 通过一个受限的 libc 调用采集时钟，没有新增依赖。作用域用仓库已有摘要算法合并本次启动标识、PID 命名空间和当前线程时间命名空间，回执仅存摘要。要求可信、正常挂载的 procfs。旧核或关闭时间命名空间的内核仅在 PID 命名空间有效、`ns/time`、`ns/time_for_children`、`timens_offsets` 都明确不存在时使用该次启动的全局时钟。本机内核配置已核对关闭 `CONFIG_TIME_NS`。启动标识损坏、权限不够、命名空间条目矛盾、采样异常或平台不支持时省略。若宿主可能整体伪装系统信息，不据此证明同机。相同摘要也不提供签名或防篡改保证。

## 本地结果

[原始区间摘录](intervals.jsonl) 和 [取样脚本](sample.py) 使用临时项目，每次对两个 12 MiB 合成文件执行真实摘要计算，复核产物和原件，未调用模型、添加等待或同步屏障。外层 `outerNs` 是 Python 调用前后的单调时钟，8 份回执均位于各自外层时间内。每份紧凑回执本次增加 251 字节。最终版本的串行对照重叠为 0，三次双路分别为 134.043、44.498、113.047 毫秒。是否产生重叠取决于本机调度，脚本按实输出。

[检查摘录](checks.log) 包含 20 项 Rust 测试及 40 项 Python 集成测试。既有 Rust 未使用导入警告 56 条，未改其他模块清理。当前工具链没有 rustfmt，未联网安装。

## 从仓库根目录复测

使用已有 Python 环境、Rust 工具链和可用的 bwrap。指定独立编译目录可避开默认 release 的符号链接。

```sh
export PYTHONPATH="$PWD/backend" STAGE_E_MODEL_ALLOW_PAID=0 STAGE_E_MODEL_ROUTE_FILE=''
export CARGO_TARGET_DIR="$PWD/backend/runtime-rust/target/r14"
export CONSOLE_CORE_BIN="$CARGO_TARGET_DIR/release/console-core"
cargo check --all-targets --offline --manifest-path backend/runtime-rust/Cargo.toml
cargo test --offline --manifest-path backend/runtime-rust/Cargo.toml
for crate in genkernel-rust core-rust runtime-rust; do
    cargo build --release --offline --manifest-path "backend/$crate/Cargo.toml" || exit 1
done
python3 docs/batch3/round14-timing/sample.py
python3 - <<'PY'
import pathlib, os
from stage_e import planner
release=pathlib.Path(os.environ['CARGO_TARGET_DIR']).resolve()/'release'
planner.KERNEL_BIN=release/'genkernel'
planner.RUNTIME_BIN=release/'gen-runtime'
from stage_e import execution
assert execution.RUNTIME_BIN==planner.RUNTIME_BIN
import unittest
tests=unittest.defaultTestLoader.loadTestsFromNames(['stage_e.test_project_host','stage_e.test_batch3_core','verification.test_review_packet'])
result=unittest.TextTestRunner(verbosity=2).run(tests)
raise SystemExit(not result.wasSuccessful())
PY
```

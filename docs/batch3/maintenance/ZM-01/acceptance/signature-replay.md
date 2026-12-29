# 签名重发与修改单中断复核

集成版本 `bb51869bfcbd9ed7c3836adc8ff050b508f11a77`。2026-12-28 20:18:35 至 20:19:25 UTC，Python 3.12.14。七个场景全部通过。`unittest` 报告 5 个测试方法，耗时 47.576 秒，进程退出码 0。其中两个重发测试方法各含原样和冲突两个子用例。

## 复核结果

| 场景 | 原故障 | 本次观察 |
| --- | --- | --- |
| 同一回执两进程续办 | `f7994c68` 只有一份签名文件，实际授权两次 | 两个独立进程共调用一次 `authorize`，只发布一份签名。另一端须返回忙或已完成。再次续办返回 `(True, 0)` |
| 发布修改单前中断 | `f7994c68` 留下临时文件，重启拒绝恢复已占额度的工单 | SQLite 已登记，在 `mandate.json` 链接前退出。目标目录无工作文件，重启后可领取 |
| 发布修改单后中断 | `f7994c68` 临时文件与正式文件共享硬链接，领取时证据核对失败 | 链接后立即退出，目标目录除锁外仅有委托文件。重启后可领取 |
| 工程回件原样重发 | `4836aae3` 多授权一次 | 返回原记录，新增授权零次 |
| 工程回件冲突重发 | `4836aae3` 先签名再拒绝 | 文件由 `blue` 改为 `green` 后拒绝，新增授权零次 |
| 独审决定原样重发 | `4836aae3` 多授权一次 | 返回原决定，新增授权零次 |
| 独审决定冲突重发 | `4836aae3` 先签名再拒绝 | 由 `pass` 改为 `revise` 后拒绝，新增授权零次 |

两处中断都让子进程在指定断点以 91 退出。重启并重提同一退回决定后，仍为原单和唯一修改单，共两单、一条退回记录。修改单保留原交付文件与退回意见。四项重发均在队列消费前进行，检查签署人本地文件和工作台收件文件的字节均未变化。

## 复跑方式

在独立工作树临时检出上述集成版本。首批三项冻结于 `ef957573`，四项重发冻结于 `ac27034e`。与后一提交逐字比较测试文件无差异，SHA-256 为 `a072e846dfa93880a954688a2e0640983aefb3e6ff153f8f1570d5c84881be4e`。

```bash
cd /workspace/decision-qa
git switch --detach bb51869bfcbd9ed7c3836adc8ff050b508f11a77
git diff --exit-code ac27034e HEAD -- backend/stage_e/test_personal_decisions_qa.py
cd backend && nice -n 14 python3 -B -c '
import unittest
from pathlib import Path
from stage_e import planner
planner.KERNEL_BIN = Path("/opt/zhan-history/site-11/backend/genkernel-rust/target/release/genkernel")
planner.RUNTIME_BIN = Path("/opt/zhan-history/site-11/backend/runtime-rust/target/release/gen-runtime")
from stage_e import execution
execution.RUNTIME_BIN = planner.RUNTIME_BIN
unittest.main(module="stage_e.test_personal_decisions_qa", verbosity=2)
'
```

只使用独立临时项目和两套抛弃式测试身份。复用本机已有 Rust 二进制。未运行浏览器、模型或真实工单。中断点限于 Linux 的 `os.link` 发布路径，未覆盖备用文件系统、断电、签名尚未保存时中断或持续 WAL 竞争。本记录不构成跨家族独审、本人签收或发布批准。

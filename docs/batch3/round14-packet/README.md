# 第十四轮 · 交接合单的只读复算

接续[第十二轮独审助手](../round12-review/README.md)，命令、授权来源和签署含义沿用原约定。先停止本地工作区和数据库写入。共享成员库须显式追加 `--organization "$ORG"`。只核对获准查看的本机原件。

```sh
PYTHONPATH=backend python3 -m verification.review_packet --workspace "$WORK" --project "$INPUT"
PYTHONPATH=backend python3 -m verification.review_packet --workspace "$WORK" --project "$INPUT" --json
```

## 核对内容

- 开启交接计划的原始授权必须同时包含查重计划和默认清单目标。先剥离两个引用，分别复算查重、交接两份计划。仅允许单独认领合单，或分别认领清单与查重。已认领的请求编号不得重复。临时发布文件不算认领。核对前后检查认领范围，并与原始请求、目标及成员履历对应。
- 文件阶段继续逐项核对原始文件、候选、交付副本、Rust 回执及请求。报告名为“交接核对”时展示内容相同的文件序号组。汇总标记“尚未生成”时只有文件证据可供检查。
- 汇总只接受 `HANDOVER.json`。内部为两个完整文件的字符串，清单按路径排列，查重先按摘要再按路径核对输入，逐字节比对同摘要文件，分组按路径排序。保留每个内层文件和外层 JSON 的末尾换行，整体与候选和交付原件逐字节比较。
- 首次汇总即须提供 `handover.python-byte-comparison-and-sums.v1` 及 `byteProof`，无重复文件时也须给出空数组。合单不接受旧查重协议的退回或补证。旧查重仍复核退回签名、父请求和补证内容。
- 输出中的序号对应原授权清单。复算不调查原授权以外的未列文件，不能证明用户身份、结算、授权来源或数据库具备独立可信性。请另行确认原话、范围、证据完整性、独审身份、公钥和结算结果。没有生成私钥、签署、审批或代替用户验收。

## 分支复核

基于 `23bdee0` 的[检查记录](checks.log)有 34 项测试，包括五项合单合同测试。派生计划和认领规则使用本地临时构造的订单。覆盖两个排序、中文路径、空文件、空证明、布尔值与数字混用、附加引用、冲突认领、旧式退回及空补证。旧版签名仍只用第六、第八轮公开原件校验。

本机测试环境提前在 `$CARGO_TARGET_DIR/release` 独立编译了 gen-runtime、genkernel 和 console-core，避免写入工作树外的默认编译链接。在仓库根目录设置 `PYTHONPATH=backend`、`CONSOLE_CORE_BIN="$CARGO_TARGET_DIR/release/console-core"` 并关闭付费模型。

```sh
python3 scripts/structural_gate.py backend/verification/{review_packet,review_sources,test_review_packet}.py
python3 - <<'PY'
import pathlib, os
from stage_e import planner
release=pathlib.Path(os.environ['CARGO_TARGET_DIR']).resolve()/'release'
planner.KERNEL_BIN=release/'genkernel'
planner.RUNTIME_BIN=release/'gen-runtime'
from stage_e import execution
assert execution.RUNTIME_BIN==planner.RUNTIME_BIN
import unittest
tests=unittest.defaultTestLoader.loadTestsFromNames(['verification.test_review_packet', 'verification.test_batch2_d_verification', 'stage_e.test_local_project', 'stage_e.test_roster_lifecycle', 'stage_e.test_local_options'])
result=unittest.TextTestRunner(verbosity=2).run(tests)
raise SystemExit(not result.wasSuccessful())
PY
```

## 合入联测

[补充检查记录](integration.log) 对应 `f3560e1` 的临时导出和本分支追加的登记核对。交接授权下除了查认领文件，还用只读模式比对工作区请求登记和全部目标目录。即使某项的认领与目标同时丢失，仍有登记也会停止核对。35 项测试通过。

两个临时工作区各有两份内容相同的文件。一个选择交接合单，提交返回运行中，推进到文件待审。另一个分别提交清单和查重任务。两组真实文件请求均由独审命令按中文及 JSON 两种输出复算，介入旧单项的孤立登记或相冲认领后都在重新读取项目原件前拒绝。只使用已有演练公钥，未创建密钥或签署。汇总合同和字节格式已作分项测试，本次联测止于文件独审，未得到整单汇总签署或用户签收。

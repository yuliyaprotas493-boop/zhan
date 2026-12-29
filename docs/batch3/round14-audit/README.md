# 第十四轮交接黑盒与并发复核

测试来自 20fa0a1，先按接口合同编写。测试仅访问回环地址，使用三份公开临时输入，其中两份内容相同。未签署测试中的任何临时订单。每次成功受理后主动断开客户连接，只读文件观察后台达到 awaiting_review，核对三条 Rust 原始回执、三份审查请求、材料路径与 SHA-256、三笔零费用结算以及唯一未执行的汇总单元。另核对全部输入未变、无报告、无用户终验、无模型调用记录。

## 测试结果

|被测版本|观察|记录|
|---|---|---|
|23bdee0|旧命令行不识别 --handover-check。七项测试中，双向单项抢占分为两个子用例，共报八次失败。|baseline.log，节选|
|f3560e1|七项首次通过。重复并发时同键请求偶发 503。另用十组全新工作区复现两次 200/503，仍只有一单，均待审且各三份回执。|f3560e1-first.log、f3560e1-race.log、f3560e1-repro.log|
|ea43f86|七项首次通过。双场景复跑至第六轮，同键两请求均 409，没有成功响应。另测二十组同键均 200/409，偶发失败仍需修复。|ea43f86.log、ea43f86-race.log、ea43f86-repro.log|
|333616d|原七项通过。连续二十轮，每轮同时提交整单与单项，再在新临时工作区同时提交两份相同请求，四十项全部通过。|333616d.log、333616d-race.log|

并发补查的 repro 日志只记录双请求状态、目标编号和待审回执计数。日志序号从零起算，空行已移除。七项全套还检查旧授权不得扩权、未授权和附加动作拒绝、预览不派工、撤权、原话绑定、重启后同键重投与互斥。重启覆盖待审时点，未模拟系统崩溃或跨主机竞争。

## 复跑

使用独立 git archive 导出产品。f3560e1 离线编译三个 Rust release 可执行文件，后两版 Rust 目录无改动，独立归档复用这组产物。HTTP 黑盒通过 TEST_STAGE_E_STATIC 指向归档根的 stage-e-genui.html，仅用于服务器启动，未加载网页或验证构建。合入测试后在已备齐 Python 依赖的仓库根目录可执行以下命令。

```sh
set -e
for name in core runtime genkernel; do
  cargo build --release --offline --manifest-path "backend/$name-rust/Cargo.toml"
done
export PYTHONPATH="$PWD/backend" TEST_STAGE_E_STATIC="$PWD"
export CONSOLE_CORE_BIN="$PWD/backend/core-rust/target/release/console-core"
python3 -B -m unittest -v stage_e.test_handover_blackbox
for iteration in $(seq 1 20); do
  echo "round $iteration"
  python3 -B -m unittest -v \
    stage_e.test_handover_blackbox.HandoverBlackBox.test_concurrent_orders_do_not_duplicate_dispatch \
    stage_e.test_handover_blackbox.HandoverBlackBox.test_simultaneous_replay_and_rephrased_request
done
```

## 另行授权的五文件离线演练

g-d2243b9c90 的真实独审记录见 independent-review.log。此次为同家族独立代理的临时 Ed25519 身份，未承担目标施工。全程未操作用户终验。审查签名只认可指定候选与对应历史。私钥仅存在于独立签名进程内存中，复核后该进程已退出。该演练与前述三文件无签名临时测试分开执行。

1. 依据原话和单一交接订单，逐项核对五份输入与第十二轮冻结摘要、候选和工作区实际文件、原始 Rust 回执与绑定材料、在岗成员与执行租约、参与历史、审核请求原文及预算。每份文件按授权路径复算后分别核准。
2. 逐字节比较原件。两组相同文件每份分别为 141、69 字节。汇总请求首次即列出两组路径、字节数和比较结果，无需退回。独立重建两份报告字符串和完整包装字节，核准汇总。记录中的摘要均为 SHA-256，长度均为 UTF-8 字节数。
3. 汇总参与人加入历史后，逐件确认原件和产物未变，新文件请求只改变参与历史引用与相应的检查记录引用。旧进程只逐项导出历史复核，已签 file-1 后暂停。服务修正至 5c0223c 并重启，四个剩余请求一并进入待审，重新检查后仅签 file-2 至 file-5。原六条执行回执均未改变。十一份签名逐一复验，六项各执行一次，零费用，无模型调用记录，未签收。
4. 另对 5c0223c 的独立归档复跑七项无签名 HTTP 测试，全部通过，见 5c0223c.log。二十轮双并发记录来自 333616d。

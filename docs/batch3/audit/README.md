# 第三批集成独立复算与回环验收

被测集成树 e6536b7，复核席仅增加独立样本与证据。同家族复核，无跨家族签字，零付费，未开启 liveDispatch。下列原始数据在集成树与指定提交间无差异。原始数据复算不构成新跑分。

## 原始记录

- bedae9a 的 construction 共 12 行，同一证明摘要，每行 8 次结算、960 测试 token、零待结。基线、已接线、另含交付补丁的整链中位数依次为 4464.550、1196.616、1096.768 ms，计入核对后为 4884.329、1387.107、1331.631 ms。七次关闭耗时合计中位数为 3217.822、38.854、32.747 ms。每版四轮，不能从后两列差值单独推断补丁收益。代理宽度矩阵 18 行各 128 个不同请求，16 路中位最快 1337.813 ms。两份存储表各 138 条通过记录，8 文件投影含最终展开及核对 591.382 ms，全量 1076.480 ms。
- 41969aa 的 40 文件顺逆序对照，每版两次均值 12.4190 → 8.6015 秒，均值之比 1.44382。加载和保存从 1191/585 下降至 671/65。99 文件单轮从 2910/1411 到 1623/124。每条均为待审。独立分段计数复算 17 行 Rust 包围区间，双路 10/10 重叠，1、2、4、8、16、24、31 路下峰值下界依次为 1、2、4、4、3、4、5。24、31 路样本文件数有变化。
- 上述均为离线实验，未证明全系统百倍提升、真实模型并发或生产可用性。

## 现场验证

- 相对 11a2c3a 两份冻结测试无改动。18 项中通过 16，固定跳过 2。旧 overlayfs 与 cgroup 项通过。跳过项仍是委派绑定和多文件跨家族端到端，原判断不会随实现自动更新。
- 新增 test_project_http.py 两项通过。以项目测试夹具提供任命、计划和授权，通过真实回环 HTTP 请求，直接检查两个输出文件、两份 Rust 原始回执、调用身份和结算状态。复投、推进和交接后回执未增改。撤权后请求拒绝且列表不展示。未挂载时项目单返回 409。测试范围为 stage_e.server.make_handler，未验证浏览器、Orca 认证或真实独审。目标保持 awaiting_review，无汇总交付物。
- 联合回归 43/43。4711ffc 在汇总前关闭接单，核对失败阻断通过，覆盖未结预留。f31671e 对设备号不同的文件增加 Linux 挂载身份确认，保留原私有文件检查，见证与迁移共用。设备号相同沿用旧判定。2299e66 单锁复核工位并在回收有变化时落盘。

在已构建本地 release 二进制的集成树根目录复核，需包含新增测试文件。Orca 测试使用顶层导入，需额外设置 backend/orca。

```sh
export PYTHONPATH="$PWD/backend" CONSOLE_CORE_BIN="$PWD/backend/core-rust/target/release/console-core"
export STAGE_E_MODEL_ALLOW_PAID=0 CONSOLE_CORE_STREAM=0
python3 docs/batch3/audit/recompute.py
python3 -m unittest discover -s tests/batch3_acceptance -p 'test*fr*py'
python3 -m unittest discover -s tests/batch3_acceptance -p test_project_http.py
PYTHONPATH="$PYTHONPATH:$PWD/backend/orca" python3 -m unittest performance.test_batch3_wiring orca.test_spend_history orca.test_spend_upgrade orca.test_batch2_b_budget_bridge genorg.test_organization
```

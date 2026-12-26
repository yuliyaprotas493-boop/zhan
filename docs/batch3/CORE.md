# 第三批核心交接

基线 integration/batch2-v1 @ 25429370a455fc7f1d9177128e66470ca02c3ed6。仅推 dev/batch3-core。总纲与八体系按 docs/batch2/A.md 指向的 e12c078 查阅。沿用 zhan.batch2.v1。

## 源码调查与实施顺序

1. request_identity.submit 认领请求，Workbench.submit 编译 Rust 工作图并登记 GenOrg。默认 run_unit、环境循环及 delegated 是不同路径。只选显式注入的 delegated，沿用 org_bridge.advance_locked 的目标锁、wave 的并行度与 started 崩溃保护、Stage G dispatch 的隔离副本和 finish 的单写入者。禁止再提交 OrgRun。
2. 现有 Ports 是回调。LocalUnit.run 已串联 C 任命租约、F 上下文、A 外发、B 原子预留与结算、Rust 写入、C 原件、E 双读、D 裁定，但仅支持 result.txt。先绑定票据、目标路径、内容及合同，以私有副本承接确定性文本写入。外层 Lease 仅关联任命，B 独占资源事实。拒绝不支持的能力，未知停发。
3. 用已有目标历史关联证据，复核已发布字节、完整参与史与独审。重启只查询，防止换适配器降级。验证双工位与汇合、撤权、预算、重投、篡改及冷接手。经验只引用可验证证据，不自动写入权限或策略。
4. 同输入记录墙钟、实际调用、占用及通过率。有效产出按固定时间内独审通过的同难度成果计。缺独审或对照不报告倍率。外部模型、跨家族独审和用户签收均须真实来源。

## 写入及集成边界

仅 backend/stage_e 的内部适配、org_bridge、专项测试，必要时 backend/stage_g/dispatch.py 内部调用点，以及 docs/batch3。总架构师保留公共契约、HTTP/SSE、默认装配、跨模块裁决和最终集成。提案为通过既有 Workbench(delegation=...) 注入可信宿主，缺权威依赖停发。旧目标不切换。回退先停止新派发，保留目标、成员库、原件、引用和预算库，逐笔核对 held/sending 和未完工位。禁止旧实现接管已绑定目标。

## 阶段一 · 受限写入

实际改动仅 stage_e 的 orchestrator、org_bridge、batch2_local、batch3_core 和专项测试。受信宿主构造 Core 后将 core.delegation 传给 Workbench。appoint 返回已有 Appointment，其中 appointment_id 指向不可变任命，current 复核宿主权限。contract_for(ticket) 返回绑定 key、plan_digest、run_digest、单路径及内容 SHA 的合同引用，review_for(key,bundle) 只查签名。store/resolve 必须持久、线程安全且按授权隔离，authenticate 核验原件来源。固定私有根与组织项目。仅接受严格单路径 fn.fs.write，不启用默认路由。原件通过 Core.raw(key) 读取。独审必需，未签不放行。

本地 Rust 1.90 release，PYTHONPATH=backend，STAGE_E_MODEL_ALLOW_PAID=0，STAGE_E_MODEL_ROUTE_FILE 为空。python3 -m unittest stage_e.test_batch2_joint stage_e.test_batch2_a_execution 基线 40/40，7.878 s。加 stage_e.test_batch3_core 和 stage_e.test_e2e_workbench 后 47/48，16.529 s。唯一失败为 test_full_chain_with_decision_pause_and_cold_handoff 要求远端不存在的 origin/task/d3-muse-validation 指向 7709819，保留断言。新测两例 0.857 s，分别一份和两份 Rust 原件，重复请求无新增，均停在独审。测试使用离线宿主身份、材料和授权，不代表生产认证或增益。

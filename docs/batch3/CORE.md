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

## 阶段二 · 并发、恢复及经验

补入 stage_e/handoff.py 内部冷接手和 batch3_measure.py。显式委派目标沿用同一受信绑定，换域拒绝。未签机器检查遇并发参与史变化仅有限刷新证据。独审查询须覆盖最新参与史，最后再次核对所有已发布产物与原件。签名引用只保存在私有目标历史。可选 retain(key, member_id, verification) 必须明确返回 True 才可提取当前正式成员的成功回执，写入原成员库的待审经验。单独审核前不可用。完成先落盘，学习写入中断可能缺候选，禁止重放。

同上环境运行下列组合 119/119，32.143 s。有 Python 多线程进程 fork 弃用告警。独审通过、汇合与学习的正例仅用合成签名检查程序逻辑。真实 Rust 回执丢包测试保持 held 且不重发。未解决上阶段远端引用断言。

    python3 -m unittest stage_e.test_batch3_core stage_e.test_batch2_host stage_e.test_batch2_joint stage_e.test_batch2_a_execution stage_e.test_batch1_flow stage_e.test_batch1_independent stage_e.test_member_binding members.test_batch2_c_members members.test_batch2_c_continuity members.test_batch2_c_port miniswe_adapter.test_batch2_b_send_once miniswe_adapter.test_batch2_b_budget_acceptance miniswe_adapter.test_batch2_b_mock_provider orca.test_batch2_b_budget_bridge verification.test_batch2_d_verification

python3 -m stage_e.batch3_measure 交替运行一工位与两工位，计时从提交到两份真实文件待审，含冷目标、临时库，不含独审等待或汇合。pairs.jsonl 十对中位数 330.84 / 265.65 ms，单个执行器回执峰值最高 1600 KiB，双工位 3/10 观察到 execution.invoke 调用区间重叠，不能推出 Rust 内部 CPU 同时执行。每次 2 份原件，无模型。早期与回归并跑六对见 pairs-under-load.jsonl，中位数 577.16 / 504.98 ms。均不代表生产有效产出。回退沿用停发与对账流程，保留经验原件，关闭 retain。

## 阶段三 · 长运行资源

原波次创建短命线程，B 的 BudgetLedger 按线程保留连接到关闭。改为单受信宿主复用有界线程池，B 的核对也经同池，波次提交部分异常仍等已提交任务结束。宿主停止接单并排空 Workbench 命令后调用 core.close()。无新调度器或常驻模型。只在 A 明确拒绝且 B 核实 absent/released 时将外层未知改为未发拒绝。丢包仍保留 held。

同机同 Rust 产物，PYTHONPATH 指向对应检出 backend，运行 python3 docs/batch3/measure_connections.py。connections.jsonl 六行版本依次为前、后、后、前、前、后，前版为 1175f39。每行同宿主连续八次新请求，每次一份 Rust 回执并待审。三轮末尾预算连接均由 9 降至 2，进程文件描述符由 27 降至 13。各版 24 次提交中位数 279.15 / 218.34 ms。首轮探查单组 216.63 / 307.72 ms，存在波动，按连接占用验收。关闭后连接列表为空。

上阶段组合加 stage_e.test_e2e_workbench，125/126，41.503 s。历史远端断言在干净基线 2542937 单测同样失败。仍有 fork 弃用及未关闭文件警告，未归因。契约检查 18 例，六端口可构造，liveDispatch=false。双线程仅一份发送权，五项 review 探针符合预期。切回先停发并关池，对账后可回 1175f39，注意旧版连接增长。

## 待总架构师裁决

1. 维持公共 v1 不变。按受信范围给 Workbench 注入 Core，必须给出稳定的任命选择、项目根、合同来源、证据认证、撤权和独审查询。禁止在宿主中复用测试的授权函数或按提案自行签发合同。
2. 本路径不支持通用脚本、在线模型或任意读写。建议先约定 F 对多份带路径输入的授权方式、B 对执行时间与资源上界的保守预留、D 对非预知摘要的独立检查原件，再按能力扩展。不得把统计分析或脚本执行伪装成文本写入。
3. 需按调用号提供受信原件解析及在途对账入口，仅限核对，不自动重放。公共投影中的独审与签收语义归总架构师。付费调用、默认切流、真实跨家族签名、生产有效产出与百倍增益均未验收。

## 阶段四 · 任命、临时成员及材料边界

F 访问材料前及验证时将宿主授权的成员、任命、模型、实例和整数 epoch 与 C 当前控制记录交叉核对。子蜂群要求负责人为在职正式成员，临时成员须归属该负责人。负责人不得签本组独审。只有宿主将临时成员明确限定于单次调用（cohort_id 等于 invocation_id），且 release_temp(key, member_id) 明确许可，才在已核对结算后经原库回收。回收保留责任史，不重用临时身份，未知结果保留待核。已回收成员不自动恢复，回退时停发、保全原件并对账，缺少相同作用域保护的旧版本只读。

新增错代次、错实例和错模型零正文读取断言，测试用正式成员持续复用，子蜂群经真实临时成员记录写入。测试审核材料是夹具，独审未代签。修复 handoff 旧缓存静默吞错，坏缓存只读查询保持未知。对本分支变动 Python 文件执行 scripts/structural_gate.py，8 文件 0 违规。

scoped-pairs.jsonl 在新成员绑定及临时成员条件下重复十对，串行与双工位待审中位数 608.63 / 457.31 ms，单执行器峰值最高 1592 KiB。本轮两路均抵达发送边界的同步测试通过，自然计时中 0/10 观察到 Rust 调用区间重叠。短写入时延受宿主检查和环境负载影响，不能以此推断稳定并行收益。此轮与阶段二的成员配置不同，禁止跨轮推算增益。

阶段三同命令 128/129，40.683 s，新增核心专项 14/14。唯一失败仍为基线远端历史引用，未改断言。仍有 fork 弃用和文件未关闭告警，HttpSse 的 stdout 管道建议由集成者核查。未改变公共路由、前端或生产装配。

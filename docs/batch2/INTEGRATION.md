# 第二批集成台账 · 首轮

基线 0f057e5533f7ca0a09e28d92e3fa2f5d429059e6，契约 5a0d99baa54d4cdd25427edbe4214f9c17f89975。以下为固定提交的抽检，分支后续变化按新 SHA 复验。集成分支只提交公共接线、探针与记录。各工位原件在独立工作区试装，未合入产品。无付费调用、用户数据、生产派发或 UI 修改。

## 逐路核验

| 角色 | 固定版本 | 结果和放行前条件 |
|---|---|---|
| A | 3cc5397e0f0d657de72d9217aa23f04587aa3169 | 分支专测 29/30。test_local_compare_splits_experiments_only 期望 completed，实为 blocked。原始回执含 bwrap: loopback: Failed to create NETLINK_ROUTE socket: Operation not permitted，随后 replay forbidden。须在可用隔离环境复验。现有 Ticket/Ports 回调尚缺 stage_e.org_bridge.build_port。保留包限定导入，集成时不得恢复 genorg 全局搜索路径。 |
| B | 69d246fd02adfc3344f3e81924d0f1fe2110dfea | 专测 16/16。额外并发试验一次预留，两次 mark_dispatched 都返回成功，实际没有外发。必须原子条件更新，第二次返回 conflict / ALREADY_MARKED，重启后仍唯一。尚缺 orca.budget_bridge.build_port。新增 budget_ledger_ops.py 需列入交接。 |
| C | 未发现约定远端引用 | 未验。不能从远端推断未提交的本地进度。 |
| D | 03431382d39182c2ceac327e72b9ae458c69e8cc | 追加测试后专测 12/12。独立合成样例 2/5 符合预期。正确样例可交、无独审不交，但空身份、候选版本不符、空证据引用均误判可交。需验证原件与完整身份，补 verification.port 和上述回归。 |
| E | 7f7d09b013ee5ddc25a57d8e2137379a33bb65b9 | 分支专测与 stage_g.tests.test_scan 合计 24/24。缺 performance.port，须保留可信副本限制。仅拉取本轮所需源文件和脚本，独立生成原始配对记录。 |
| F | 未发现约定远端引用 | 未验。待撤回和跨域真实测试。 |
| G | dd7ae6a5174cb6fc643ec5efdea5be65a07f0dfc | 冻结测试本地 16 通过、2 跳过（跨项目隔离、个人记忆撤回）。G 报告其独立 Bubblewrap 环境原版与第一批旧端到端均 5/6，剩历史 Git ref 断言。该提交中未见报告所列浏览器截图。需补可查截图、端口契约验收和最终候选复验。 |

以上 A/B/D/E/G 均从同一基线向前，按提交比较文件清单、逐文件校验 blob。各自不得合入协调分支。只读本表及对应任务书，已开工者直接补适配和回归。

## 宿主和运行方式

- 在仓库根目录配置 PYTHONPATH=backend。运行 python3 scripts/check-batch2-integration.py --contract-only 核对 18 项样例。去掉 --contract-only 仅在已检查的候选副本中使用，构造端口并打印 JSON，未齐返回 2。constructed 仅表示可构造。
- 独立服务增加 --batch2-preflight，goal_web 挂载可设置 ZHAN_BATCH2_PREFLIGHT=1。两者均默认关闭。启用后在临时根目录、拒绝授权和禁止访问实际材料的条件下构造，再销毁实例。原有鉴权 GET /api/stage-e/integration 只读快照。未开启时 not_configured。实际独立 HTTP 返回 200，未授权访问测试为 403。
- 生产装配预留 stage_e.batch2_host.Assembly(root, authorize=..., resolve=..., store=...)，宿主必须提供可信身份、材料解析与存储。B–F 先装配，任一未构造则 A 不参与派发。CheckedPort 校验请求、身份关联及必要响应字段，结果不明时不重发。此阶段 liveDispatch=false，未将用户命令送到候选端口。旧工作台继续原执行路径。严禁把构造状态当作可用授权。
- 运行 python3 scripts/check-batch2-send-once.py 和 python3 scripts/check-batch2-review.py 需对应工位代码。0 为样例符合预期，1 为存在阻断，2 为未接入。两者均不发真实请求。工位更新后应同时验证其标准端口，内部 API 改动需适配探针，保留原验收语义。
- 退回时关闭预检，必要时切回协调提交的原宿主。未迁移生产存储，无需重写账本。正式集成前仍须按契约逐笔核对未知状态、测试停发切回，保留独审和用户签收。

## 实测与复现

Rust 三个 release 产物和 V9 构建产物复用同一基线。隔离工作区首次缺 dist 导致两项挂载检查失败，恢复同版构建后复验。原公共入口在拒绝超长请求时偶发 Broken pipe，现保持 400 与原大小限制，仅限已鉴权请求在拒绝后限时限量丢弃残余数据。组合首轮 Rust 预算检查 0/10、Orca 报 organization 缺 core_decisions，根因是 Stage E 在全局导入路径加入 genorg，去掉这项路径注入后过测。

```sh
export PYTHONPATH=backend STAGE_E_MODEL_ALLOW_PAID=0 STAGE_E_MODEL_ROUTE_FILE=""
python3 -m unittest stage_e.test_batch2_host stage_e.test_batch1_flow stage_e.test_batch1_independent stage_e.test_ledger_and_route stage_e.test_goal_web_mount stage_g.tests.test_admission stage_g.tests.test_scan stage_g.tests.test_stage_g stage_g.tests.test_stage_g_api miniswe_adapter.test_budget_identity miniswe_adapter.test_budget_crash_restart miniswe_adapter.test_budget_unknown_outcomes
```

公共宿主 80/80，31.532 秒。在 A+B+E 源码试装副本开启 ZHAN_BATCH2_PREFLIGHT=1，对上一命令追加以下模块，117/117，40.698 秒。两组重叠，均有未关闭文件 ResourceWarning。

```text
performance.test_batch2_e miniswe_adapter.test_batch2_b_budget_acceptance miniswe_adapter.test_batch2_b_mock_provider orca.test_batch2_b_budget_bridge
```

另跑 stage_e.test_batch2_a_execution、python3 -m unittest discover -s tests/batch2_acceptance 和两项独立探针。117 项中不含 A 专测、D 反例、B 双发送资格探针或 G 留出集。全批未通过。

[本机 E 复测原始数据](integration-scan.jsonl) 使用 scripts/benchmark-batch2-e.py --suite exact --pairs 5。因本地为镜像提交，测试包装层仅将 BASE 指向相同内容的本地基线（原检查的 scan.py SHA-256 保留），缺 /sys/fs/cgroup/cpu.max 的硬件信息标未知。四种实现、每种五次、每次 257 个检查点，20 条 trace 一致。相对全量配对加速中位值为通用受控 17.64×、独占写入实验 103.70×（范围 55.64–111.14×）。相对第一批分别 10.08×、59.25×。仅限 256 个 16 KiB 文件、128 轮每轮改一个的扫描负载，未测整体交付加速。独占实验不启用。

## C 工位补丁接入更新

C 分支 dev/batch2-c-members 提交 b4ef738beaa965935e6201687f36592adfd0e81a，基于第一批固定版本，吸收外部补丁 7143204、cf9fb61。旧 SQLite 成员档案保留，按职责拆分。新增 lease_versions 与领取、交接同事务写入。每组织独立数据库，项目、目标、修订和单元用于校验归属。未登记版本的历史仅作责任追溯，不授权控制。模型家族由可信映射提供，缺失保持 null。history 覆盖已登记租约及既往代次，不能据此证明未登记执行者的独立性。

- members.port.build_port 通过宿主 resolve(assignment_ref) 读取 org_id、project_id、goal_id、unit_id、revision、assignment_id、runtime_id、model_id。宿主须先验证权限。store(kind, value) 持有历史快照。control_lease_id 只在受信进程内传递，严禁记录到投影、日志和上下文。
- Stage E Workbench 的可选 member_binding 参数接收 stage_e.member_binding.MemberBinding。宿主指定组织和项目，select(key) 提供真实任命下已获准的当前控制凭据。仅显式启用的新目标记录 memberScope。工具外发前复核，在原始回执落盘后关联成员事实。成功回执自动归还控制，迟到结果仅归原主并进入待核。冷接手保留绑定，进程重启必须由宿主重新注入，缺失禁止新发。
- 仍未自动选任成员。默认 V9 未开启成员派发。仅验证 Stage E invoke_bound 所经路径，环境工具与 Stage G 委派路径仍需分别接入。没有接通在线模型或代签审核。
- 离线复验需同版本 Rust release 产物和真实 dist 目录。首次使用指向外部目录的 dist 符号链接导致两项挂载断言失败，换回同版实体构建目录，保留原路径检查。
- 回退先停止新派发并逐项核对在途，保留档案与原始回执。旧宿主不识别 memberScope，禁止用其恢复已绑定目标。

```sh
export PYTHONPATH=backend STAGE_E_MODEL_ALLOW_PAID=0
python3 -m unittest -v members.test_batch2_c_members members.test_batch2_c_continuity members.test_batch2_c_port stage_e.test_member_binding stage_e.test_batch2_host stage_e.test_batch1_flow stage_e.test_batch1_independent stage_e.test_ledger_and_route stage_e.test_goal_web_mount stage_g.tests.test_admission stage_g.tests.test_scan stage_g.tests.test_stage_g stage_g.tests.test_stage_g_api miniswe_adapter.test_budget_identity miniswe_adapter.test_budget_crash_restart miniswe_adapter.test_budget_unknown_outcomes
```

本轮选定回归 101/101 通过，32.776 秒，含 18 项成员测试、3 项真实入口绑定检查；仍有未关闭文件 ResourceWarning。

## 第二批六端口离线候选（未独审，未启用默认派发）

父提交 02015eb50db71782d53f1c0701dda6941cbfd0e7，契约 zhan.batch2.v1。下列为选择性移植的来源，未合并各分支历史，未复制大体积性能原始记录。G 的冻结测试保留在原分支，未改断言。

| 路 | 本轮依据 | 集成处理 |
|---|---|---|
| A | 3cc5397e0f0d657de72d9217aa23f04587aa3169 | 保留旧委派和请求幂等，合并 Workbench 构造参数。旧委派和 member_binding 同时配置时拒绝执行，防止漏掉成员检查。新增 v1 dispatch。 |
| B | ed1af0f58c24eaf0a042836ffff7f7df8ffafd89 | 既有 SQLite 租约同事务存资源明细、作用域和调用身份。发送资格和控制凭据摘要同时写入。跨池总额、保护额度及各非 Token 项显式上限同时生效，未知用量保留整笔。 |
| C | b4ef738beaa965935e6201687f36592adfd0e81a | 复用成员任命、租约、历史与真实回执。 |
| D | 1a450875a144c0dd8f225d3023f328fb985c3bbb | 拒绝空施工史、缺身份、空原件引用与矛盾证据。新端口要求宿主证明记录来源、覆盖清单、合同检查项和明确用户回执。 |
| E | 03a555c866df2d79103f3ae130e3667b634f5ae6 | 独立全读清单。补齐 payload_hash、共享租约、响应模型及停止后连接回收。dbOps 仅作诊断。关闭基准两侧均使用一次性 Rust CLI，排除常驻 Rust 进程两根管道和空闲回收线程，保留原泄漏断言。 |
| F | 未取得单独分支，本轮在集成分支实现 | 元数据授权在正文之前。按任命、用途、策略、运行实例和模型隔离，验摘要、去重、限长、撤回并失效派生上下文。 |
| G | 6e5315df6955a5a5ee240171a0a8aded3ea20ed1 | 仅由集成者在隔离副本加载原测试，未代签。 |

### 实际边界

受信宿主入口为 backend/stage_e/batch2_local.py 的 LocalUnit.run。单个私有、零 Token 预算根目录，单元级文本写入，固定 result.txt。调用方先持久分配 key 和真实任命，提供不可变、同内容同引用的 store/resolve、实时 authorize、policy、记录来源 authenticate、模型家族映射和 steps 上限。policy 必须核对任命和现行权限，只返回已获准元数据和完整祖先链。回执、上下文原文与凭据不得进入公开视图。禁止将这些依赖直接交给请求者控制。

合同显式绑定目标版本、来源、预期字节摘要及 content 条款。C 领取、F 编译、A 协调 B 预留及发送前复核、Rust fn.fs.write 真实执行、回执入账及 C 归还、E 双读、D 评估。LocalUnit.evaluate 再次核对文件与历史。未知不重发，先核原件和在途占用。审批、跨家族独审和用户验收仍须外部权威记录。

此路径没有切换默认 V9 HTTP 目标执行。原 A 多席委派与本轮单元路径独立，尚需逐能力接入同一受信宿主。未验证外部付费模型、多设备撤回、真实供应商金额对账、全链并发或百倍增益。撤回使引用失效，原始材料的保留与清除由宿主负责。回退先停发、保留原数据库和原件、对账在途，再切回上一版入口。不可用旧账本写入已有资源向量的根目录。

### 可复核测试

隔离检出，PYTHONPATH=backend，STAGE_E_MODEL_ALLOW_PAID=0，复用基线三个 Rust release 和实体 dist。离线镜像的基线提交别名 ceade20，扫描器按固定 SHA-256 核验。正式仓库默认读取 0f057e5533f7ca0a09e28d92e3fa2f5d429059e6。仅本机回环上游及临时数据。

- python3 scripts/check-batch2-integration.py 覆盖 18 份样例，六端口可构造，liveDispatch=false。review 五例符合预期，send-once 两线程仅一份发送权。
- python3 -m unittest stage_e.test_batch2_joint 共 10/10。含真实 Rust 成果、改写拒交、重启拒重发、未知保留、跨项目检索前拒绝、派生撤回、缓存、保护额与多资源回滚。测试用宿主授权和内存引用库，未签独审。
- python3 -m unittest miniswe_adapter.test_batch2_b_send_once miniswe_adapter.test_batch2_b_budget_acceptance miniswe_adapter.test_batch2_b_mock_provider orca.test_batch2_b_budget_bridge verification.test_batch2_d_verification 共 33/33。
- python3 -m unittest discover -s backend/performance -t backend 共 52/52。不是整机性能提升证据。
- 上节 101 项加 stage_e.test_batch2_a_execution 共 130/131。比较任务探针受阻，仍有 ResourceWarning。
- 将 G 冻结 tests/batch2_acceptance 原样放入临时副本，python3 -m unittest discover -s tests/batch2_acceptance 共 18 通过、2 固定跳过。跳过项为跨项目与个人撤回。本轮自测另覆盖，不能抵扣独审缺项。
- 单列 python3 -m unittest stage_e.test_e2e_workbench。候选和直接父版同机均 1 通过、4 失败、1 异常。比较链原始错误为 bwrap: loopback: Failed to create NETLINK_ROUTE socket: Operation not permitted。保留隔离要求。须在允许该沙箱的环境复测，并由未参与施工的审核者对候选 SHA 补验后再决定是否启用。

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

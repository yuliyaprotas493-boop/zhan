# 绽 · 第二批公共接口与数据契约 v1

**冻结给 A–G 的施工约定。** [机器可读字段表](ports.json)与本文共同生效。仅定义新增的进程内适配层，尚未在产品中实现。施工方保留已有工作，内部名称和存储可沿用旧实现。与旧任务书冲突的接口、文件归属、验收条件以这里为准。冲突无法兼容时交回最小差异，禁止自创 v2 或放宽必需条件。

## 1. 依赖和唯一写入者

- V9 保留 POST /api/stage-e/goals、requestId 和原有 executionFacts。Stage E Workbench 独占新目标推进、工作图与重试决策。Stage G 接收委托单元，不再次提交同一个目标。旧 Orca 目标仍归原主。
- 总集成者独占 HTTP/SSE、request_identity.py、views.py、生产装配、开关、前端和跨模块迁移。A 负责调度与向下调用。B、C、D、E、F 只消费传入的事实与权威引用，不反向调用 A，不互相导入新端口。G 只测。无常驻新服务、无第二份总账。
- PYTHONPATH=backend。A–F 在 ports.json 指定模块各导出 build_port(*, root, deps)，root 为宿主分配的隔离 pathlib.Path，deps 为宿主可信依赖字典。返回对象仅要求 handle(message: dict) -> dict，同步、无网络监听。构造不得发起任务。A 从 deps["ports"] 按大写角色 B/C/D/E/F 取其他端口，禁止硬编码测试实例。各方可私有扩展依赖供测试，必需生产依赖须列出。宿主通过 `deps["resolve"](ref)` 取已授权不可变材料，`deps["store"](kind, value)` 保存 JSON 值并返回不透明引用，访问前后按作用域复核。账本与原始回执仍由原责任者持有。
- A 调用 C.acquire、F.compile 后 dispatch；dispatch 内部在每次实际外发前做 B.reserve、F.validate、C.check、B.mark_sending、最终准入复核，任一失败不发。每次实际模型或工具调用都单独记号。外部回执先落盘，B.settle，结果不明 B.hold。施工后 E.snapshot/verify、C.history、D.evaluate，由宿主推进交付。此处 A 的协调逻辑与总集成者的生产装配分离。单人任务只省去不适用的步骤，省略依据必须来自宿主授权。
- 角色代码仅区分施工职责。下文 E 端口指扫描工位，Stage E 指运行宿主。

## 2. 消息及版本

请求恰含 v、op、key、data。v 固定字符串 zhan.batch2.v1。op 取字段表中的小写操作名，按目标端口区分同名操作。data 为对象，表中 required 全部出现。响应含 v、op、key（原样回传）、status、code、data。status 取 ok / waiting / denied / conflict / unknown / error。ok 的 code 为 OK 且 data 至少包含 on_ok 字段；其余 code 使用稳定大写下划线标识，data 可为空或含可核对引用。ok 代表操作得到有效答复，调用者仍须检查 current、valid、matched、deliverable 和实际 state。未知版本/操作、缺项、类型错误返回 denied + INVALID_CONTRACT，零副作用。未配置返回 denied + NOT_CONFIGURED。身份重用但内容不同返回 conflict + ID_CONFLICT。版本过期返回 conflict + STALE_VERSION。已可能外发时异常优先 unknown + OUTCOME_UNKNOWN。waiting 不表示已施工。不得将异常映射为真值放行。

key 固定包含 org_id、project_id、goal_id、revision、unit_id、attempt_id、invocation_id。前三个为宿主确认的非空字符串，revision 为从 1 起的整数。后三级为非空字符串或 null。仅目标级 history/evaluate 可全空，单元级操作必须有 unit_id，A、B 必须三级齐全。层级不得跳空。E 和 F 允许单元级。history/evaluate 的目标级查询可使用全空后三级，F.revoke 以来源所在单元发起，撤回影响范围按授权与来源而非调用单元裁剪。租约归属以组织、项目、目标、版本和单元为范围，不能因换尝试绕过控制。

- 请求号由 V9 在用户新提交时生成。响应丢失复用原号，同文新意图换号。保持既有 requestId 格式和原请求体摘要算法，旧无号请求不能宣称去重。
- goalId → goal_id，unitId → unit_id，invocationId → invocation_id。旧整数 attempt 转十进制字符串 attempt_id，既有调用号保持原样，不解析其分隔符。修订和重启不得回收历史调用号。一次尝试含多次实际调用时每次先持久分配唯一 invocation_id；重投同一调用绝不换号。request_hash 为实际调用语义参数的规范摘要，排除传输时间和凭据。原始请求哈希与此分开。
- 业务 ID 与 *_ref 均为非空字符串，引用禁止携带原文、密钥或任意文件路径。*_refs 为引用数组。候选和证据按不可变版本解析。所有时刻为 UTC RFC3339，epoch、expected_epoch、policy_version、max_chars、chars 为非负整数，布尔不得冒充整数。初次 expected_epoch=0。所有摘要为 SHA-256 小写 64 位十六进制。新增 JSON 摘要使用 Python json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False) 的 UTF-8 字节，禁止浮点、重复键与键名强转。正文原始字节直接哈希。
- 不得从请求者自报的 ID、角色或标志派生权限。宿主绑定组织、项目、授权与当前版本，接收端核实。未知用 null，空列表仅代表已核实为空。只读查询、重放 SSE、刷新、快照恢复不得执行工具、模型或结算。

## 3. 每个端口的事实与判断

| 工位 | 规范 |
|---|---|
| A | work_ref 指向不可变工作单，至少含条款引用、能力、依赖、允许写入范围、输入、输出和预算上界。state 为 succeeded / failed / unknown，前两者须有真实 receipt_ref。未接纳返回非 ok。A 的 dispatch 每次只承载一次外部效果，work_ref 多步骤由上层调度按步骤拆分。已发未知不准再派，已知失败须经宿主授权新尝试。结果与交付分离。 |
| B | resources 和 usage 是数组，每项为 {pool_id,unit,amount}。pool_id 非空，unit 为 tokens、steps、slots、bytes、ms 或 money:USD:6 等明确币种与十进制精度的最小单位，amount 非负整数，未知用 null。每池每单位最多一项。resources 是保守上界，硬限未知拒发，usage 未知不能当零。reservation_id 只标记资源预留。state 取 reserved、sending、held、settled、released、absent。lookup 未命中为 absent，reservation_id 与 usage 可为 null。 |
| C | control_lease_id 只标记控制权，禁止与 B 的 reservation_id 混用。当前持有人由有效任命、单调 epoch 与 expires_at 共同判定。check.current 为布尔。handoff 用旧代次原子比较更新，旧主仅能补历史。release.state= released。history 为目标版本的完整施工参与记录，participants 数组每项含 member_id、runtime_id、model_family、evidence_ref，身份缺失用 null，history_ref 指向同一记录及覆盖范围。 |
| D | machine 取 pass/fail/pending，review 取 pass/fail/pending/not_required，acceptance 取 pending/accepted/rejected，deliverable 为布尔，reasons 为稳定原因码数组。review_ref、acceptance_ref 可为 null。合同决定是否需独审，缺证不得豁免。deliverable 仅表示可交用户，accepted 只能来自该版明确用户回执。 |
| E | workspace_ref 仅解析到宿主受控副本。controlled 为布尔，需宿主确认独占才启用。manifest_ref 指向按现有 tree_hashes 口径的相对 POSIX 路径→摘要映射，artifact_digest 为整张映射规范摘要。verify 独立全读，matched 为布尔，不一致返回实际清单和摘要并阻止交付。现有 symlink 标记或被排除路径不能证明内容完整，D 对合同要求却未覆盖的对象拒绝放行。 |
| F | purpose 为非空用途名，material_refs 仅为候选范围。context_ref 指向获准上下文，source_refs 为实际依据，chars 以 Python len 计。validate.valid 为布尔，撤回、换岗、用途或权限变化需重验。revoke 必须核对 authority_ref，返回失效引用。 |

## 4. 原子性与恢复

1. C 对同一单元原子领取。B 按实际调用号与请求摘要幂等预留，禁止同号改内容。跨池有固定占用顺序，部分失败只释放有未发证据的部分。额度不能越过共同父限额。
2. mark_sending 在可能外发前持久化。仅首次成功转换 reserved → sending 的调用者拿到一次发送资格。重复 mark_sending 一律 conflict + ALREADY_MARKED，不得重授。发送端核对最新控制代次和授权。阻断后有明确未发证据才 release，否则 held。未知先核查，禁止通过新尝试重发。此契约不承诺跨外部系统的全局恰好一次。
3. settle 必须核对原件、调用号、供应商回执身份和内容。相同回执幂等，不同内容隔离待核。held 可迟到结算，租约过期不释放未知余额。迟到结果只归原调用，绝不恢复旧控制权。
4. 每次修订登记旧新依据。未变且证据可复验的工作可保留；受影响条款、候选变化、审批对象变化使相应结论失效。无法判断扩大复验。关闭新路径先停发，保留历史查询与对账，不做双写双发。

## 5. 合入门槛

每路先跑 [字段表与样例](ports.json) 的本端口往返、缺字段、错版本、重复与冲突测试，另跑本任务书。样例是合成数据，不是通过证明。不可用的依赖只在测试注入，生产缺依赖必须拒绝。旧接口兼容靠本端口转换，不在七个分支复制公共定义。A–F 不相互合并。G 独立冻结测试后再验总集成 SHA。接口变更只交差异提案，总集成者统一发布版本。

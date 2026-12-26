# 双副本和账本连接的隔离接线

本轮基于 `7fbd03539578426be64846111267f2edd4855337`。仅在 backend/performance 和新增基准脚本中实现，未改产品入口。结果、复现脚本及失败样本见 [IO.md](IO.md)。沿用 [上轮关闭顺序与回退](CLOSE-WIRING.md)。建议由集成者分别控制复制、会话连接、快照复用，开关缺省关。测试脚本的 patch 只允许在隔离子进程中使用。

## 一次遍历生成两份独立工作区

接线位置为 stage_g/org_runner.py 的 OrgRun.execute 中两次连续 copytree。沿用原 sourceDir、base、candidate、IGNORE、受信授权范围和清理流程。构建两个全新的兄弟目录，返回之前不得向席位、审查者或其他读者发布任何一个。示意调用如下。

```python
from performance.workspace_pair import copy_pair

# Only after the host establishes exclusive access and a stable local source.
if host_enabled and private_static_posix_tree:
    info = copy_pair(src, base, candidate, ignore=IGNORE)
else:
    shutil.copytree(src, base, ignore=IGNORE, symlinks=False)
    shutil.copytree(src, candidate, ignore=IGNORE, symlinks=False)
```

- 优先用于小文件多的本地独占源。源和目的父目录必须由宿主控制、互不重叠，不含挂载别名或并发写者。函数检查常见重叠和目录身份，不能替代宿主隔离，不能提供随时变化目录的一致快照。源不稳定时应先获得可信快照，无法获得则中止。
- 每个普通文件只读一遍，以最多 256 KiB 的块写两个独立 inode。覆盖空文件、短写和末尾增长检查，复查文件及目录身份，保留 copystat 的权限、时间与可复制扩展属性。源中的硬链接也分别复制。没有共享可写文件、跨任务缓存或指向真实源的链接。访问时间可能因读取更新，不能作为版本证据。与 copytree 一样，副本构建没有额外的逐文件持久保证。
- 不跟随内部符号链接、FIFO 和设备文件。若工作负载依赖原复制语义，事先由宿主按原有安全政策选择旧路径。遇到链接、检测到变化、短写失败、目标已存在或空间不足时中止，清理本次新建目录，拒绝发布。清理本身失败或进程被杀时，隔离残留目录，从新任务目录重建。禁止对可疑输入自动降级为跟随链接。
- 大文件为主时保留原复制路径。对混合目录可在独立压测后显式设 `kernel_threshold=2*1024*1024`，Linux sendfile 从同一源描述符分别传输两次。2 MiB 是本机出现明显退化的观察点。此路径主要用于规避用户态搬运退化，未证实其普遍优于原版。系统调用不支持时拒绝发布，不能把部分写入续作成功。
- 所有复用点都在首次交付工作区之前结束。两份目录就绪后照常运行候选扫描、归属、独立终检、审查材料构建、功能与安全验收前后重读以及制品核验。源端统计量不能代替任何验收证据。

## 每本账一条连接

建议先启用 `SessionLedger`，只有经多轮观测证明重复汇总明显的场景才启用 `VersionLedger`。这两个类型继承原 BudgetLedger，复用原建表、限额、预留、去重、结算、冲突、恢复和查询语句。无新表，无协议迁移。SessionProxy 负责在原 WakeBudgetProxy 排空之后断开连接，关闭后的核对与迟到回执继续走原来的短连接路径。

1. 总集成者可给 miniswe_adapter/budget_proxy.py 的 BudgetProxy 构造函数增加受信宿主传入的可选 ledger_factory，默认 BudgetLedger。只替换构造账本时调用的类，完整转传原始参数，包括 seed、费用、令牌和步数限制。不要接收来自任务、网络或席位的任意工厂参数。
2. 共享代理在 stage_g/budget.py 的 UnifiedBudget 构造处，席位代理在 miniswe_adapter/runner.py 的 build 处。选择 SessionProxy 与会话账本时必须成对构造。单选 SessionProxy 仍会沿用原账本，单选会话账本却忘记排空后 detach 会泄漏连接。下方伪代码中的 ledger_factory 是待集成参数。
3. 保持一项调用的预留在转发之前单独提交，结算单独提交。SQLite 必须支持线程使用，采用本地可靠锁、WAL、synchronous=FULL、默认自动检查点。每个连接用 RLock 串行访问，写入仍用 BEGIN IMMEDIATE，读取仍为独立事务。不得跨请求保留读事务，禁止跨 fork 共用连接。线程间只共享本实例，不跨任务或账本池化。
4. 沿用唯一宿主所有者约束。代理初始化会执行原 recover，禁止对有活跃所有者的同一本账并行启动代理。其他合法账本连接仍可事务性访问，主文件及 WAL、SHM 不能由外部替换、删改或分开复制。备份使用 SQLite 一致性备份或完全排空后的存档。长读可能阻止检查点，需监控 WAL 大小和磁盘余量。
5. 在入账后、启动失败或执行抛错时也要释放资源。所有者先停止新任务，等客户端写完调用记录，排空席位并逐笔导入，共享代理最后停。detach 在处理线程全部退出之后、最终快照之前调用。快照从新连接读取。直接使用会话账本时必须在 finally 中 detach。跨进程只传原有可信回执，不能传 Python 对象。
6. 仍需防止原 _finish 过早发布状态。所有应归入的记录齐备后先排空、重查、核对，再做最终签收决定。重复调用、账目漂移、冲突、遗漏、未知用量和未决都不能凭缓存放行。保留未知费用为空值，严格沿用已知费用要求。原验收与独立审查必须照常通过。双层调用按共享账本累计一次。

```python
# Integration sketch only. Requires the optional factory argument above.
factory = VersionLedger if allow_observation_reuse else SessionLedger
proxy = SessionProxy(control, upstream, secret_getter, ledger_factory=factory, **original_options)
try:
    proxy.start()
    # Existing approved host lifecycle, including waiting for all callers.
finally:
    proxy.stop()
```

## 失效、故障与回退

- VersionLedger 只保留最近一次汇总的浅拷贝，字段都是标量。每次尝试复用时，在同一条连接上先读取 PRAGMA data_version。外部提交后版本不同则全查，任何本地写事务在开始前清空旧值。版本检测和访问受同一把锁保护。检测后恰好并发提交时，观察值最多对应检测时刻，不能跨后续调用承诺仍然最新。预留与结算从不根据缓存授权。连接已关闭、主文件身份变化或查询异常时不返回缓存值。
- 接口限于当前固定的只读查询和独立写事务。新增写入路径、相同连接上的直接 SQL、连接池、重连或未知版本语义都会破坏失效条件。不能确保时关闭此优化。对历史很长但只读较少的账本，聚合仍随记录数增长。未缓存 entries、lookup、逐笔凭证或独立验收数据。
- 写入或提交异常回滚并向上抛出，回滚本身失败则拒绝继续使用该实例。进程崩溃后先确认原所有者已退出，再按原规则恢复未决。恢复只处理遗留活动预留，不直接退款，不重放结果不明的外部请求。
- 退回时先停止新准入，确认现有代理全部排空并核对账本。之后新任务可按 VersionLedger → SessionLedger → 原 BudgetLedger 顺序关掉优化。保留原账本及所有日志。不要在发生 I/O 错误的同一笔操作中自动切换实现重试。
- 预编码状态文件方案只作失败对照，不建议接线。正式路径仍保留原 GenOrg 状态保存、事件追加、锁和同步协议。

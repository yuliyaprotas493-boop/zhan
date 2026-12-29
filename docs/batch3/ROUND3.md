# 第三轮 · 工作台与 GenOrg 授权

从 3004423 继续，沿用 zhan.batch2.v1。cb2b3fd 修改 Stage E 与专项文档。ProjectHost.submit、advance、view、handoff 签名不变。元数据只对委派核心目标取消缩进，继续逐个持久化任命、派工、结算和恢复边界。文件输出冲突以路径和祖先集合检查，禁止同一个材料引用冒充不同的清单文件。复用经验在待审和最终放行时重新检查宿主许可、原成员、项目、模型、策略和已确认的经验 ID。撤销复用许可后阻断交付，不重派工具。

## 交总架构师

仅提案变更 GenOrg。应用 `git apply docs/batch3/genorg-check-station.patch` 后，SchedulingMixin.check_station(goal_id, station_id, intent_generation, station_generation, paths) 在同一个文件锁下加载一次，先回收，再验证目标归属、两代版本、有效资源、工位状态和每条路径。共用 check_write 的路径校验。回收事件、退出宽限时间和共享板截断都要保存；纯检查不再增加 revision。请确认 revision 的消费者允许只读核验不递增。没有该方法的宿主仍走旧路径。方法存在时只接受布尔 True，拒绝和异常均不回退，禁止缓存授权。

## 证据

round3 下 core-before、zhan、core-fast 分别对应旧版、仅分支和分支加提案。真实临时文件、Rust SHA-256 回执和 SQLite。宿主任命和材料为离线夹具。每个文件一次回执和一次独审查询，均停在 awaiting_review，未签字。下表为单次 8 工位测量，另有并发测试进程，不能作为稳定倍率。

|文件|版本|GenOrg 读取|保存|秒|
|---:|---|---:|---:|---:|
|40|旧版|1191|585|11.86|
|40|分支|1191|585|8.97|
|40|含提案|671|65|10.13|
|99|旧版|2910|1411|59.58|
|99|分支|2910|1411|40.64|
|99|含提案|1623|124|28.54|

另行串行顺逆序复测 40 文件，paired40.jsonl 每版两次，旧版平均 12.42 秒，含提案 8.60 秒，约 1.44 倍。四次计数均与上表相符。

rust.jsonl 记录含提案工作台处理每文件 12 MiB 的自然计时。按 Rust 时长向下取整并与宿主包围区间取保守重叠下界。双路 10/10 有重叠。1/2/4/8/16/24/31 路配置的实际峰值下界为 1/2/4/4/3/4/5。前五档固定 16 文件，吞吐 2.26/2.30/3.28/3.79/2.93 文件每秒。后两档文件数为 24 和 31。四核配额下不能把工位数直接算作有效并发。未证明系统 100 倍。更高并发需要保留汇总工位并由总架构师核准容量变更。

## 复核

沿用 CORE.md 离线参数，指定 CONSOLE_CORE_BIN 为 release 绝对路径，GENAI_SPANS_DB 指向临时库。两份工作树分别执行 CORE.md 的联合测试并追加 stage_e.test_project_host stage_e.test_e2e_workbench，均 145/146。唯一失败为冷交接断言 origin/task/d3-muse-validation 的 7709819，git ls-remote 未找到该远端分支。未伪造引用。另以独立进程执行 genorg.test_organization 均 14/14。合在一个解释器运行时另有两项 Orca 失败，GenOrg 测试把顶层 organization 绑定到自身，遮蔽 collector.organization。建议 GenOrg 测试改为包内显式导入。分进程原测试 Rust 核均 10/10。未调整测试断言。

    PYTHONPATH=backend python3 docs/batch3/measure_transactions.py
    PYTHONPATH=backend python3 -m stage_e.project_measure
    PYTHONPATH=backend python3 -m unittest docs/batch3/test_station_proposal.py

最后一项只在应用提案的树上执行，4/4。含提案的隔离副本未写入公共分支。回退时先撤销独立提案，分支保留旧路径；如需完全还原，再逆序 revert 本轮文档与 cb2b3fd。已有 JSON、回执和账本均不需转换。

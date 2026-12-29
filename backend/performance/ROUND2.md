# 代理正式接线与隔离测量

分支从 212f765 继续。2344bed 接入共享 UnifiedBudget 与 runner 的席位代理，复用原预算账本、请求处理和真实性校验。缺失或不可读的 cgroup 指标返回 null。容量不明时宽度脚本拒绝加载。未修改 HTTP/SSE、UI、生产配置和 org_runner。

**交付阻塞**　请总架构师在当前分支应用 `git apply backend/performance/patches/org-finish.patch`。仅在 OrgRun._finish 汇总前停止接单并排空，汇总后要求账本与调用明细一致。未结项保留核对并禁止通过。旧 lifecycle.patch 包含已经落地的改动，不能重复套用。未合此补丁时原有 _finish 会将未结预留误判通过，禁止据此放行。原样 performance 74/75，失败 test_unresolved_hold_blocks_otherwise_passing_finish。隔离应用补丁 75/75。原样 Stage G 主流程、准入、扫描和 B 身份、单次发送 46/46。

## 本机数据

四核配额，16 GiB，overlayfs，其他离线任务并行，墙钟有噪声。原始记录在 evidence/round2。construction.jsonl 四轮顺逆序，每次新进程，12/12 通过。实际 run_org、本地两层代理、六个依赖席位写文件、grep 验收、重放与核账。上游和席位策略使用离线夹具，无真实模型、无付费。独审回复由夹具按内容生成，不能作为真实独审签字。各列独立中位数，单位 ms，阶段有包含关系。

|版本|整链|七次关闭合计|席位请求至写完|其中写文件|验收|复审|额外核对|含核对|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|212f765|4465|3218|200|1.24|109|84|235|4884|
|接线|1197|39|194|1.02|119|85|184|1387|
|含交付补丁|1097|33|129|0.81|108|89|255|1332|

每次 8 次结算，960 测试 token，零待结，证据摘要相同。前一组 chain.jsonl 未分拆席位内部，整链 4353 → 1202 ms。额外核对包含独立重放、计时与审计开销。含补丁与仅接线的小幅差异不能归因于补丁。未达系统 100 倍。

width.jsonl 四个 BoundedProxy，各 32 槽，回环上游固定等待 100 ms。每档三轮，每轮 128 个不同请求，2304 个全核过。1/4/8/16/32/64 路中位 ms 为 15296/4062/2304/1338/1373/1690，实际上游峰值中位 1/4/8/16/27/51。16 路本机最快。此矩阵仅衡量代理，不外推工具执行。

## 工作区和状态实验

incremental.project 只接收宿主捕获的私有 Pack 和固定代际。精确读集只给声明输入的工具；验收必须从原始完整快照叠加获准字节变化，另建两个完整目录。暂限替换现有文件并保留元数据。1024 文件一次捕获 85.8 ms，六对样本，8 文件临时双树 12 ms，全量 515 ms。含最终全量展开和逐文件校对分别 591 和 1076 ms。当前 project 每次仍核算完整快照摘要。未接普通席位或公共验收。

实验 StateJournal 在 BEGIN IMMEDIATE 前冻结状态和事件，锁内重验 revision/seq，再原子提交，保持 WAL + FULL。常驻 Rust 格式化结果直接交 SQLite BLOB。storage.jsonl 与 bytes.jsonl 各 138/138 含崩溃恢复及字节比对。后者 2000 项、16 次保存中位 ms，原存储 352，常驻 Rust 205，实验 SQLite 185。两轮负载不同，不能单独断言省去转码的收益。此格式未迁移正式 GenOrg 或预算数据。

## 复核与回退

设置 PYTHONPATH=backend、CONSOLE_CORE_BIN 为本地 release 绝对路径、CONSOLE_CORE_STREAM=0 和本机回环免代理。构建 indent.so 和 pack-writer 按 BATCH3-WIRING.md。before 使用 212f765，finish 使用当前分支加 org-finish.patch 的独立副本，历史多模式脚本另需 trees/integration 指向干净 25429370。

    python3 -m unittest discover -s backend/performance -t backend
    python3 scripts/benchmark-batch3-round2-chain.py "$before" "$finish"
    python3 scripts/benchmark-batch3-performance-width.py --widths 1 4 8 16 32 64
    python3 scripts/benchmark-batch3-projection.py
    python3 scripts/benchmark-batch3-performance-storage.py --root "$S"

先逆序回退研究提交，再 revert 2344bed。若另行集成交付补丁，应先撤回该补丁。保留待核账数据。

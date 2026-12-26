# 第三批第二轮 · 项目宿主

从 e40aa9f74dc5d863b4b054acc9739423835f0995 继续 dev/batch3-core。写入仅 backend/stage_e 和 docs/batch3。沿用 zhan.batch2.v1，不改公共装配、HTTP/SSE、UI、B 底层和性能模块。

## R2.1 宿主调用

在 PYTHONPATH=backend 的受信进程中使用，宿主提供隔离私有根、只读项目根及原有权威依赖。只向内部集成者开放。不得把任一回调或文件根交给请求体指定。

```python
from stage_e.project_host import ProjectHost

host = ProjectHost(private_root, project=project_root, org_id=org, project_id=project,
                   parallelism=4, step_cap=100, authorize_plan=authorize_plan,
                   authorize=authorize, store=store, resolve=resolve, policy=policy,
                   authenticate=authenticate, family=family, appoint=appoint,
                   current=current, cancelled=cancelled, review_for=review_for,
                   release_temp=release_temp)
try:
    view = host.submit(plan_ref, request_id=request_id)
    # 有新的权威审核材料时由负责推进的命令调用，查询只用 workbench.view。
    view = host.advance(view["id"])
finally:
    host.close()
```

- 核对 CORE.md 中的宿主回调约束。authorize_plan(scope, ref) 在解析前确认授权，scope 含 org_id、project_id、project_root_digest。计划必须不可变、已授权且不含凭据。重启复用同一根及引用库。每个私有根仅一个受信宿主。旧 Workbench 默认值不变。
- 计划字段为 org_id、project_id、objective、policy_version、jobs；多个任务另须 index_ref。jobs 为 1–31 个任务，按顺序分配 file-1 等编号。每项有 op、sources、output、expected_sha256（最终文件字节）。多任务追加 index 工位，按已复核真实相对路径与摘要产生 manifest.json。32 站上限含汇合。独立文件同波次按授权容量分批，资源不足仍由 GenOrg 拒绝。
- sources 为获准不可变描述符引用，resolve 后是带 text 的对象，text 为单行 JSON，字段 path 和 sha256 对应项目相对路径和原件摘要。index_ref 的 text 为单行 JSON 对象，唯一字段 index 为 true。F 必须对每份来源给出对应任命的真实授权、摘要和撤回链。审批、独审原件与签收仍由宿主负责，不将测试的通行回调接入生产。
- hash 和 stats 对单文件调用 Rust fn.sha256、fn.text.stats，由现有执行器将结果按 JSON indent=1 写入。单输入最多 24 MiB。replace 另指定 old、new，唯一命中，concat 按引用顺序以换行拼接，UTF-8 文本合计至多 2 MiB，均走 Rust fn.fs.write。只生成 work/<goalId>/ 下的独立候选，禁止改原件、覆盖其他单元或跟随链接。每次外发独占一个 B 步数预留，D 必须通过独审。

## R2.1 自然计时

STAGE_E_MODEL_ALLOW_PAID=0、STAGE_E_MODEL_ROUTE_FILE 为空，python3 -m stage_e.project_measure。原始记录 round2-intervals.jsonl。每文件 12 MiB，输入为临时合成数据，真实 Rust、SQLite 和双读验证。计时到待审，含目标、任命和宿主开销。两路十对有十对自然重叠，重叠下界中位 115.83 ms。使用单调时钟包围 invoke，内部 Rust durationMs 向下取整。若外层区间 [a,b]、内层时长至少 d，则 [b-d,a+d] 非空部分必然在内层执行区间内。该指标不代表 CPU 同时占核数。没有同步屏障或人为延迟。

|申请路数|文件数|总毫秒|实测同时执行下界|
|---:|---:|---:|---:|
|1|16|9553|1|
|2|16|5754|2|
|4|16|4942|4|
|8|16|3855|4|
|16|16|4737|4|
|24|24|7667|4|
|31|31|12021|3|

四核配额下同输入单次最快为 8 路，约 2.48 倍。24 和 31 路仅作容量验证。不能推断端到端独审交付增益。回退先停发、排空、关池，保留全部数据库、计划、工作区和调用原件，held/sending 逐笔核对。e40aa9f 不识别项目单元，已有项目目标只读，不在旧版重发。

python3 -m unittest stage_e.test_project_host stage_e.test_batch3_core stage_e.test_batch2_joint stage_e.test_batch2_a_execution 共 61/61，25.577 s。离线审核正例仅测试程序分支，未取得真实跨家族签名。

## R2.2 已知失败与经验

hash、stats 可在获准任务中附 alternate（单份不同的备选来源引用）。仅当真实运行已结算、D 对私有候选明确报告 EVIDENCE_FAILED，且宿主纯查询 authorize_rework(key, bundle) 持续明确授权，才允许使用第二次尝试。第一份实际回执和被拒候选仍可核查，拒绝发布。二次尝试换调用号和 C 代次，并在发送前核对原件。相同要求、目标路径、工具和输出摘要不变。第二次仍失败就停止。F 策略须区分备选材料和必需材料，只给获准的来源元数据，不得将未选备选标为必需。未知、授权撤回和预检失败不触发返工。

开启 retain 后沿用正式成员库。经验需另走原成员库的独立审核。reuse(key, member_id, strategy) 显式许可时，按同项目、同成员、模型范围、相同配方摘要查询已确认的有效经验，允许先选已验证的备选材料。每次仍须重新通过 C 和 F。复用不复制经验、不跳过施工和审核。更换来源、路径或预期摘要后不套用旧策略。

python3 -m unittest stage_e.test_project_host stage_e.test_batch3_core stage_e.test_batch2_joint stage_e.test_batch2_a_execution members.test_batch2_c_continuity members.test_batch2_c_members members.test_batch2_c_port 共 84/84，31.815 s，有既有多线程 fork 弃用提示。独审和经验确认记录是夹具。在同一标题、输入和质量约束的新请求中实测 Rust 调用从 2 次降到 1 次；无授权 1 次后阻断，备选也错误时 2 次封顶，撤回后无第二次调用。结构闸门 9 文件通过。回退先禁用 reuse、retain 和 authorize_rework，停发排空后保留成员库和所有失败原件，不将已有返工历史交由旧宿主重跑。

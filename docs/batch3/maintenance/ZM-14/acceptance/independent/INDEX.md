# ZM-14 独立验收原件索引

候选一为 `6f411f17ed45d1c529af24e0c6db07d98b27b249`，候选二为 `177b80cb1f135de70c5184186152f9e36e895195`。下表中 01 和 02 分别表示两个候选，各次运行的同名 `.status` 记录返回码。输出未删减。测试目录及一次性角色随夹具销毁。

| 原件 | 用途 |
| --- | --- |
| `CRITERIA.md` | 读候选前冻结的六条验收条件。历史事实取自 `eec451a5` 的 ZM-11 中止记录，原流程按 `5e6f8ae6` 核对。 |
| `independent.py`、`extension.py`、`run-checks.sh` | 最初 15 项及追加 9 项，共 24 项。两次脚本和条件摘要相同。运行前后以 git diff 核对候选后端和 CLI。 |
| `run-01.txt`、`run-02.txt` | 原始 24 项结果，含首跑完整异常、工作台摘要、命令行工单状态。 |
| `followup.py`、`followup-01.txt`、`followup-02.txt` | 3 项补充核查，覆盖有效施工状态、坏指针无写入、事实声明字段和摘要。包含复测项目，不能与主测试简单相加。 |
| `check-pause.py`、`check-pause-01.txt`、`check-pause-02.txt` | 以真实夹具后端响应调用候选界面的 matchesDevelopment 和 commissionedRecords。脚本返回码只说明采集完成，是否通过以 acceptedByParser 及 flags 为据。 |
| `quota.py`、`quota-02.txt` | 单工单额度在登记前后及重启后均未释放。 |
| `verify-evidence.py`、`evidence-check.txt` | 交叉核对原始输出、版本、测试项、异常改正、五组状态及限额。 |
| `SHA256SUMS` | 收录报告、索引、判据、实际执行的脚本及其原始输出和返回码。在本目录运行 `sha256sum -c SHA256SUMS` 可逐一核验。 |

使用 Python 3.12.14、Node 24.22.3，工作根为 `/workspace/scratch/zm14-independent`。运行脚本使用已配置的测试环境，Python 以 `-B` 启动，`PYTHONPATH` 指向候选的 backend，临时目录限制在工作根。CLI 走实参解析和分派。损坏记录额外走 main 入口并隔离 boot。未运行发布包或连接浏览器。测试复用 stage_e.test_review_meter_qa 的一次性工单和引擎校验替身，在原独审代码发布接件后显式触发 TimeoutError，禁用其他推理。原故障原因未据此判定。

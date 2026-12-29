# ZM-06 暂停、停用与中断复核

候选 `f43a604e3300f5685e9badfa049ad6195ccf3464`，安装包 `manifest.json` 的 SHA-256 为 `70798a134db766a2ec7c2df450990f0d081a289e328289fc9de4e50e37ce5c3e`。

从同版源码根目录执行以下命令。测试只复用 `test_text_commission_qa.Commission` 的临时个人空间、开项和重开助手，不重复运行该模块的旧用例。未提供安装包时用例会跳过。

```sh
source /workspace/scratch/envz
export PYTHONPATH="$PWD/backend"
export ZHAN_QA_PACKAGE=/opt/zhan-history/site-10/zhan-project-f43a604e/zhan-project
nice -n 14 python -B /opt/zhan-history/site-09/childwatch.py python -B -m unittest -v stage_e.test_text_stop_qa
```

## 实测设计

四个临时工程共用一对新登记的本机岗位，各授权一张工单。输入为带 CRLF 的 `notes/天气.md` 和不需改动的 `untouched.rst`。规则为将「云朵」统一替换成「棉花云」。工作台使用项目路由、正式队列和持久记录，测试逐步推进服务，桌面授权回调调用当前工程的授权检查。仅第一项运行实际在途工单。

| 用例 | 观察节点及断言 |
|---|---|
| `test_pause_then_missing_reference` | 用工程共享锁允许领件，暂缓独占提交。看到该工单的领件记录后调用正常暂停入口。见到暂停标记时要求子任务仍在途，随后释放共享锁。检查无施工回件且并非仅等锁超时。恢复后要求同单交回候选，剩余额度为零。进入试用后移走独审端未改动的一份原件。检查无独审决定、写入计划及签收，重开核对拒绝。放回原件后复核整棵参考目录、试用指针和额度。 |
| `test_revoked_after_commit` | 在扣单事务已提交、工单目录尚未发布时注入一次 I/O 中断。工程撤权期间要求不能重开、不能凭原请求补发。测试恢复原授权后冷开，检查只补出同一工单，重试和另一个窗口都指向原编号，额度仍为零。 |
| `test_reviewer_stop_blocks_both_roles` | 领件前停用复核程序。仅推进服务的退避时钟，监测两端是否被调用。检查三次后转为待核对，后续不再尝试。保持 STOP 跨过关停、新会话和重新登记，要求拒绝重开与换发，原公开身份不变。仅在用例清理时移除临时标记。 |
| `test_truncated_candidate_is_not_replaced` | 在临时回件目录放入一段截断的 JSON，无签名。正常队列处理并重开，检查原回件未被覆盖，不启动岗位或发起试用，工程明确显示阻塞，额度不变。 |

本组不打开浏览器，不调用模型，不签收。测试没有读取私钥或自行签署结果。中断注入只覆盖一处事务边界，未模拟突然断电。首次受阻后的停止节点用于检查未发生后续写入，不代表已验证所有后续交付阶段。

## 结果

[原始输出](stop-f43a604e.log) 记录 4 项检查，耗时 73.966 秒，退出码 0，无跳过。日志中首单的两条 `Mismatch` 分别对应在途暂停与独审缺件。另一单三条 `Mismatch` 对应保持停用后的三次条件检查，未启动岗位进程。截断回件触发 `JSONDecodeError` 后，重开仍保留原始回件且状态为阻塞。撤权用例在授权恢复、重开后读到了同一条已扣单记录。上述节点未发现新增阻断。

原始输出 SHA-256 为 `0647e7f5c58049b39abbe060485da0d7e79747242e31ece511e7df16dab85620`。

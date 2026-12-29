# ZM-06 接单与续办复核

复核基线为 `42ec4ac60b4fa56c50605b5e6cdd63363b3fa0c0`，包入口为同版 `zhan-project/start.py`。不签收，不提交用户数据，不调用模型。这里使用自己的临时工程，不使用其他验收组的样本。下列检查保留对产品行为的要求，已知问题对旧版会报错。

## 怎样重做

在对应源码根目录，把 `ZHAN_QA_PACKAGE` 指向同版完整解压目录。缺少包时两个真实岗位用例标为跳过。建议使用同版包内四个二进制，避免从其他工作区借用构建产物。

```sh
source /workspace/scratch/envz
export PYTHONPATH="$PWD/backend"
export ZHAN_QA_PACKAGE=/opt/zhan-history/site-10/zhan-project-42ec4ac6/zhan-project
nice -n 16 python -B /opt/zhan-history/site-09/childwatch.py python -B -m unittest -v \
  stage_e.test_text_commission_qa \
  stage_e.test_work_order.Issued.test_idle_and_restart_before_and_after_submission
```

## 证据范围

- `Commission` 在临时 XDG 隐藏目录开个人空间，用包内入口登记两端、按岗位启动真实短进程。工作台和服务由同版源码在测试进程内启动。沿用 `test_work_order.Issued`，通过项目路由交办，逐次驱动真实队列和服务，关停并重建工程对象。浏览器会话、事件通知和桌面授权回调由测试夹具替代。复核了工单级暂停和项目级撤权。未模拟进程突然断电、浏览器交接或并发抢占。
- 正常输入含三份材料，Markdown 和 JSON 共改三处，另一份原样保留。检查原话、不同公钥、独立原件、施工签名、试用结论签名、完整报告重算、实际副本与两份原件、额度和签收记录是否保持为空。预期文件、汇总、历史复核三批累计 2、3、5 份回执，不能多派一次。
- `Admission`、`JsonRules` 和 `Packet` 直接对照接单及后续环节的实际函数，不对这些用例声称已运行完整交付。4 MiB 材料仅在内存生成。旧受托流程用例沿用原工程作者、独审员和旧版工单协议，范围到试用请求和重开后的工单复核。

## 42ec4ac6 已定位的差异

| 输入或操作 | 接单后才暴露的差异 | 期望 |
|---|---|---|
| 改 `a.txt` 的「云朵」，未改的 `book.rst` 两章间保留分页符 U+000C | 真实工程只剩 0 张，施工无回件。`text_scope.plan` 只对命中文件查控制字符，`revision_edits` 对完整副本逐份检查 | 无法保真交付时应在登记工单前拒绝，保留 1 张 |
| 路径长度 212、213、230 的 ASCII 文本文件 | 接单只计算 `candidate/` 前缀。真实输出另加 `work/g-1234567890/`，三种长度分别变为 240、241、258。后两种超出 `change_review._written` 与 `change_download._collect` 调用的 `read_source` 路径上限 | 212 应能办。更长的路径在交付不支持时应在扣单前说明 |
| 原始 JSON 为 `{"value":"\u0031"}`，把“1”改成“2” | 直接改末尾的 1 时，解码值也恰好由 1 变成 2。接单仅核对命中数与解码后的文本，独验能识别该处落在转义内并拒签 | 必须在接单前拒绝该位置 |
| 两个 2 MiB TXT，每份首尾为 x，中间均为双引号，改 x 为 y | 共四处，前后均为 4 MiB。只算两条实际编辑记录，序列化后已达 16,777,276 字节，超过工单 16,777,216 字节上限，还没加说明与签名 | 应在扣单前检查回件和证据能否完整编码 |
| 同一工程先交合法句子，换一个请求编号再发末尾多换行的原句 | `development_intake._intent` 去掉空白，去重命中时不再经过 `describe` 的整句校验。该问题不造成二次扣单 | 与首次输入时相同，换行应拒绝，合法重试仍返回同一工单 |

## 实测记录

本次包清单 SHA-256 为 `f3444aedb799b722c7341f3ef70cf433de7fb30df8c28d614b220aac9a6b3e19`。[合并运行日志](review.log) 记录 6 项测试，耗时 202.772 秒，退出码 1。上表 5 类问题共触发 6 次失败，其中路径边界占两次。日志仅去掉第 1、4 行末各一个半角空格，原始输出 SHA-256 为 `1c200f536c42e5e7c4dd13b619f9a7a5d58b4849cd42397eebfd40e79ff02d72`。

`test_resume_until_receipts` 的换行子用例实得 200，此后继续执行到完工，其他断言没有报错。第一条 Mismatch 来自试用阶段创建撤权标记后未产生决定，恢复授权并重开后正常续办。第二条 Mismatch 是分页符用例未能交回施工候选。原受托工程重启用例未出现回归。本记录没有验证修复版，也不构成产品签收。

另有一处待实测。按现有源码，退回要求改为 B 后，新单实际按 B 执行，`owner_return._commit` 却保留初次原话 A 作为新单正文。`development_intake._register` 使用正文生成去重依据，重新交办 A 时可能指向执行 B 的工单。此次未操作本人退回或签收。

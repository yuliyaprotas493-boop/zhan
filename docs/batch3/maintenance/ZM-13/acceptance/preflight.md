# 前置回归 82e6d5f0

本次为脚本和流程的前置回归，单独保存。包提交 `82e6d5f08d548b3a84752c6ef8cd3e358961517a`，ZIP SHA-256 为 `045eee972f6a6c17b8d52041f9347ffeda5a596e4bf2a31402f9dde1f6c3daab`。两次均用新建的空白测试空间。

1. [首次](smoke-82e6d5f0/partial.json)已显示两种[返回选择](smoke-82e6d5f0/03-offer.png)，实际点击“返回并接收回件”后 continue 和 launch 均返回 200。脚本按文字工程的两字段请求判断而中断，见[首轮输出](smoke-82e6d5f0/browser.log)。按普通受托工程约定，进一步核对 offer 及提交时均有布尔值 relay 为 true，且提交字段恰为 session、preview、relay 三项。未将脚本中断当作产品缺陷。
2. [复跑](smoke-82e6d5f0-retry/partial.json)中 g-ad5067b8bf 在关停前台工程后由测试作者交回，用户留在个人页。实际看到[等作者](smoke-82e6d5f0-retry/04-author.png)和[等独审](smoke-82e6d5f0-retry/05-review.png)。一次性测试复核员以独立原件复原试件，按冻结预期逐字节比对三个文件，保留[核对日志](smoke-82e6d5f0-retry/fixture-check.json)。仅对该隔离测试夹具走测试决议，产生 5 份回执。应用随后生成自动核对报告，verdict 为 PASS，完整性、任务和自动交付核对均为 true。
3. 继续在原话等待 120 秒，仍未看到“有回件”。[中断页面](smoke-82e6d5f0-retry/interrupted.png)提示“有些工程暂时无法核对，请勿重复交办。”[复跑输出](smoke-82e6d5f0-retry/browser.log)记录超时。**这个前置包未满足完整交付路径。** 本次未重新打开工程、下载或签收，不能将自动核对结果当作用户已收到回件。后续增加进度响应状态、blocked 数量与阶段的只读记录以定位问题，不更改成功条件。

为便于在线阅读，复跑文本去掉了错误提示末尾的一个空格。[未改动的输出](smoke-82e6d5f0-retry/browser.log.gz)以 gzip 封存。

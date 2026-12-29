# 399c0a9a 受托工程进度实包复验

**个人空间能区分原来都显示为“已交办”的三个时点。** 实测原话、改动、授权和判断口径与[旧版](../README.md)及[冻结条件](../criteria.md)一致。使用相同[浏览器脚本](../progress.py)，在全新的空白个人空间建立单独的测试工程，只有一张 g-0af0aeec7b。以下为[原始记录](result.json)中卡片与详情的实际文字。

| 操作后的事实 | 卡片与详情状态 | 截图 |
| --- | --- | --- |
| 已交办并关停工程 | 第 1 轮 · 等待工程作者交回，你暂时无需操作。 | [卡片](author-card.png) / [详情](author-idea.png) |
| 作者已交回，未开工程、尚无试件 | 第 1 轮 · 工程作者已交回，请打开原单继续核对。 | [卡片](submitted-card.png) / [详情](submitted-idea.png) |
| 打开同一工单生成试件后再关停 | 第 1 轮 · 修改已送审，等待独审员审查。你暂时无需操作。 | [卡片](review-card.png) / [详情](review-idea.png) |

- 作者实际领取本单全部 3 份源码，修改订单中文文案和帮助，保留英文文件，交回完整目录。浏览器未打开原工程，约 12.5 秒观察到下一次进度读取，详情提示“点「核对原工程」，确认授权范围后点「打开原单」。”未产生试件。此耗时只代表本轮观察。
- [只读请求断线](offline.png)提示暂时无法核对，请勿重复交办。恢复后[仍需打开原单](restored-idea.png)。用户确认打开才生成试件，实际原话及两个输出摘要准确。重开后焦点、原工单摘要、剩余 0 张和模型调用 0 都符合预期。
- [暂停后](pause-idea.png)仅提示需进工程查看，不再显示送审进度。[改写后](old-idea.png)保留旧单标记。[撤去授权](revoked.png)后重新读到 items 空、blocked 为 1。无新单、无独审决议、无签收、无付费操作。
- 应用本身的查询地址带 view=progress，正常响应 HTTP 200。原有 phase 仍为 recorded，新增 progress 字段。暂停后是 attention，无 progress 字段。检查原响应没有回传测试正文、文件路径、工单号、身份或证明数据，未存会话及进度定位值。浏览器请求客户端的两次独立补充查询仍为 403，不把该结果充当默认地址的兼容性证据。

[浏览器首轮](browser.log)退出 0。[首次离线复算](first-recompute.log)按旧包 CLI 的“正在核对回件”逐字核对，遇到该版新文案“工程回件待核对”而中断。仅在复算中按本版完整提交号核对新文案，继续逐项核对同轮、同单、文件状态和界面三种进度，补充检查责任方、轮次和开单动作提示。[重新复算](recompute.log)与旧包均一致。没有更改实包脚本或原始记录。

在仓库根目录运行，输出目录每次选新的名称。

```sh
source /workspace/scratch/envz
D=docs/batch3/maintenance/ZM-12/acceptance
APP=/opt/zhan-history/site-10/zhan-project-399c0a9a/zhan-project/start.py
REV=399c0a9a5c6c20753aaea4de028a4ecde3c586ab
SHA=acfeded335c6572bcc424a0a0709bdbc4f592c383489aca028ba54a75142524d
nice -n 8 python -B /opt/zhan-history/site-09/childwatch.py python -B \
    "$D/progress.py" "$APP" "$D/repeat-399c0a9a" "$REV" "$SHA"
nice -n 8 python -B /opt/zhan-history/site-09/childwatch.py python -B "$D/recompute.py" "$D/candidate-399c0a9a/result.json"
```

# 直接看 V9 的实际操作

[桌面对话和组队 · 75 秒](desktop.mp4) · [单聊到蜂群研讨 · 98 秒](journey.mp4) · [群里点名、评价和中止 · 74 秒](feedback.mp4)

三段录像来自实际 Chromium 页面。保留操作顺序，缩短等待，部分画面延长停留，无声。桌面流程未启用模型，另外两段使用本机模型。真实推理在这台机器上仍需数分钟，不能按视频时长估计等待。

![一处查看单人、群聊和研讨](desktop.png)

| 单聊 | 看谁正在回复 | 查看蜂群意见 |
| --- | --- | --- |
| ![Muse 的原话](contact.png) | ![一位回复，两位排队](queue.png) | ![负责人汇总](swarm.png) |

## 自己核对

[启动指南](../../docs/batch3/maintenance/README-project.md) · [旧功能与缺口](../../docs/batch3/maintenance/V9-ORG/legacy.md) · [研发交接](../../docs/batch3/maintenance/V9-ORG/README.md) · [复测方法](retest.md)

- [下载本期验收记录与截图](evidence.zip)，解压后可运行 `sha256sum -c SHA256SUMS`。这个文件仅包含证据。完整代码和运行包构建说明见[仓库首页](../../README.md)。
- [19 项原始结果](results)包括 [本机研讨](results/journey.json)、[中断恢复](results/feedback.json)、[工单退回](results/conversation.json)和[测试账户签收及复用](results/learning.json)。
- 全部测试在隔离的本机空间完成。真实用户没有签收。没有启用对外派发、付费账户和生产设备。

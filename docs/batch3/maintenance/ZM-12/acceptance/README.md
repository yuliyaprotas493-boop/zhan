# ZM-12　关掉受托工程后，个人空间能否说清楚在等谁

**9ea2f266 实测中，同一张工单经历三个阶段，个人空间的三次读数完全相同。** [原始记录](baseline/result.json)和[复算结果](baseline/recompute.log)来自本人为测试新建的临时普通受托工程 g-2a9f25e398，授权上限 1 张。原先观察到的成员名册工单只提供问题线索，并未用作测试对象。实测遵循[预先固定的条件](criteria.md)。

## 对照

| 同单实际阶段 | 是否已有试件 | 卡片与原话详情 | 原始截图 |
| --- | --- | --- | --- |
| 等待工程作者 · 第 1 轮 | 无 | 已交办 | [卡片](baseline/author-card.png) / [详情](baseline/author-idea.png) |
| 正在核对回件 · 第 1 轮 | 无 | 已交办 | [卡片](baseline/submitted-card.png) / [详情](baseline/submitted-idea.png) |
| 等待独审 · 第 1 轮 | 有，尚无独审意见 | 已交办 | [卡片](baseline/review-card.png) / [详情](baseline/review-idea.png) |

1. 在新个人空间保存想法并改成冻结原话，用三份公开测试文件和两份本次新建的夹具公开身份新建普通受托工程。开项不花工单。[核对原话](baseline/01-preview.png)后[只交办一次](baseline/02-progress.png)，返回个人空间，确认工程端口关闭。
2. 临时作者在关停期间领取，核对原话和全部原件，把“已返还”统一为“已退款”后交回。i18n/zh-CN.json 与 help.md 各改一处，i18n/en.json 完整保留。原件和实际提交目录摘要在 candidate 字段。作者交回后观察 18 秒未等到自动刷新，重载个人页后仍显示“已交办”。此时没有独审试件。命令行阶段中的“正在核对回件”不能据此解读为工程服务正在运行。
3. [模拟断线](baseline/offline.png)只在本浏览器阻断一次个人页的只读进度读取。页面提示“有些工程暂时无法核对，请勿重复交办。”恢复后仍是[同单原话](baseline/restored-idea.png)，尚未生成试件。点“核对原工程”，核对原授权和剩余 0 张，再点“打开原单”，才恢复工程、定位原单并生成第 1 轮试件。单独在本次自建临时工程核对试件编号指向的请求、原话、工单和两个输出摘要，未领取独审任务。返回个人空间，工程已停止，原话旁仍只说明“已交办”。
4. 再次打开同单，点“暂停派工”后返回，个人页[提示需进工程查看](baseline/pause-idea.png)。改写想法后[明确标为旧单](baseline/old-idea.png)。在这个临时夹具撤回开发授权后，[个人页改为待核对](baseline/revoked.png)，已不可从该原话打开工程，接口返回 items 空、blocked 为 1。

## 数据范围

- Chromium 390 × 844 触控模拟，单窗口。浏览器原界面自己的进度 GET 成功，未带参数。前三个时点均为 recorded。响应字段为 changed、id、link、phase、revision、title、topicId。不含工单正文、源码、路径或证明。日志记录字段名，不保存登录凭证或关联定位值。两次补充请求的 403 与界面原请求分开，见[诊断记录](diagnostics.md)。
- 每次查看前后的单据、阶段和文件摘要一致。个人页只读时未切换端口、无工程授权预览和额外写请求。只有用户确认两次重开时恢复原单，两次重开均显示本机调用 0、剩余 0 张。未调用模型、签收、签署独审或请求复用，未估算其他操作员费用。
- [浏览器输出](baseline/browser.log)最后的 1 表示完成测试但无法分辨三个阶段，应用本身正常退出。脚本调试中断和首次记录分别保留，不计为产品差异。离线复算只验证日志中可重复计算的条件，详情措辞、角色和行动建议另逐项查看截图。

## 重跑

使用同一[安装包脚本](progress.py)，原始 ZIP 与解压目录并列。每次指定全新的输出目录。候选包仅替换路径、完整版本、ZIP 摘要、输出目录。

```sh
source /workspace/scratch/envz
D=docs/batch3/maintenance/ZM-12/acceptance
APP=/opt/zhan-history/site-10/zhan-project-9ea2f266/zhan-project/start.py
REV=9ea2f2665c4bcb43d04f003e8775f49b590926c9
SHA=ffe97495d1d8d5eaeb97fb98ec5a0567b73ea69bc377203dd084615920ce526f
nice -n 8 python -B /opt/zhan-history/site-09/childwatch.py python -B \
    "$D/progress.py" "$APP" "$D/repeat" "$REV" "$SHA"
nice -n 8 python -B /opt/zhan-history/site-09/childwatch.py python -B "$D/recompute.py" "$D/baseline/result.json"
```

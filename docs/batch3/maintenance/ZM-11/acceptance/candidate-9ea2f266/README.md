# 9ea2f266 真实安装版行为复验

**原姓名筛选保持可用。** 从“成员名册”点“按职责”，输入“复核”后可直接看到兵部二席负责“前沿调研与复核实验（智囊团）”，项目汇总负责人负责“汇总已复核的文件结果”。分别打开两张档案，返回仍在同一筛选结果，焦点在刚才的人身上。未交办任务。

沿用[原话](../wish.txt)、[冻结判据](../criteria.md)、[原版记录](../baseline/result.json)和[浏览器脚本](../roster.py)。脚本及原 ZM-01 检查未改。真实安装包首轮直接运行完毕。Chromium 156.0.8078.79，一轮结束后再开下一轮，每次新建临时空白个人空间。记录包括[首次标准输出与退出码](browser.log)、[两轮的名册、输入、身份核对和操作数据](result.json)及[离线复算输出](recompute.log)。

| 片段 | 名册职责逐行匹配人数 | 桌面 | 窄屏 | 返回的成员 |
| --- | ---: | ---: | ---: | --- |
| 预算 | 1 | 1 | 1 | 资源总管 |
| 统一架构 | 1 | 1 | 1 | 总架构师 |
| 履历 | 1 | 1 | 1 | 吏部 |
| 验收 | 2 | 2 | 2 | 独立审查官、Muse（总指挥） |
| 复核 | 2 | 2 | 2 | 兵部二席、项目汇总负责人 |
| 授权项目 | 4 | 4 | 4 | 文件核验员 1、2、3、4 |
| 椰林降雪 | 0 | 0 | 0 | “没有匹配的成员，换几个字试试。” |

姓名按原片段输入即生效。“一席”保留三行，“核验员”保留四行，“总”跨三组保留六行。独立对照两轮记录中每一组的姓名、任职状态和顺序，均与原版一致。26 行都显示对应的完整职责。中文组合输入期间结果稳定，确认后才更新，清空恢复全表。

每轮档案读取 13 次。其中原 ZM-01 检查定位文件核验员 3，另从姓名“总”打开三组各一人，从职责结果打开九次，包括四位不同编号的文件核验员。档案对应身份正确，返回名册后保留输入、名单及焦点。席位对照公开目录的 founder，其余按 id。空白名册没有两个逐字同名的成员。

| 视口 | 名册 | 复核 | 授权项目 | 档案 |
| --- | --- | --- | --- | --- |
| 1280 × 844 | [首屏](1280-start.png) | [跨组](1280-cross.png) | [编号](1280-numbered.png) | [核验员 3](1280-identity.png) |
| 320 × 568 | [首屏](320-start.png) | [跨组](320-cross.png) | [编号](320-numbered.png) | [核验员 3](320-identity.png) |

窄屏首屏可见两个筛选模式、输入框和第一位成员的完整职责。滚动查看名单、连续打开档案返回后，模式按钮随名单上移，截图中可见“回到开头 ↑”和输入框。四名同职人员需纵向滚动，四张档案均可打开。没有横向溢出。窄屏为触控模拟，中文组合事件也由浏览器模拟，未测试实体手机或系统输入法。

## 未派工及费用证据范围

两轮各自的 before 和 after 均为 discussion-only、额度 0、工单空。operatorReceipts 为 0。每轮 15 次正常目录读取和上述 13 次按选择读取档案。每次输入期间 duringFilter 均为空，页面唯一 POST 为本机 launch，错误及拦截均为零。没有外网、模型请求、付费动作、工单、签收或任务回执。这里只核对了此次行为产生的操作，没有另读成本账本或执行任何程序审查，不能据此推算其他环节的费用。

## 复跑

保留首轮目录，用新目录输出。应用 ZIP 与解压目录并列。

```sh
source /workspace/scratch/envz
D=docs/batch3/maintenance/ZM-11/acceptance
APP=/opt/zhan-history/site-10/zhan-project-9ea2f266/zhan-project/start.py
REV=9ea2f2665c4bcb43d04f003e8775f49b590926c9
SHA=ffe97495d1d8d5eaeb97fb98ec5a0567b73ea69bc377203dd084615920ce526f
(cd "$D/../../ZM-01/acceptance/frozen" && sha256sum -c SHA256SUMS)
(cd "$D/candidate-9ea2f266" && sha256sum -c SHA256SUMS)
nice -n 7 python -B /opt/zhan-history/site-09/childwatch.py python -B \
    "$D/roster.py" "$APP" "$D/repeat-9ea2f266" "$REV" "$SHA"
nice -n 7 python -B /opt/zhan-history/site-09/childwatch.py python -B \
    "$D/recompute.py" "$D/repeat-9ea2f266/result.json"
```

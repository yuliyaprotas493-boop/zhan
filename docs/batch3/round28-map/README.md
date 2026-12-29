# 同一愿望里的第二处界面文案

在 d904ce11 上，入口已经能沿事件找到状态和条件。例如「记一件事」能找到显示分支，但窗口里没有下游的「仅讨论」。本次只检验选定入口后，作者在原预算内能否看见另一个指定控件。

## 复现

使用仓库已有的固定版 TypeScript 5.9.3 和 Node。从仓库根目录执行

```sh
PYTHONPATH=backend python3 -B -m unittest stage_e.test_source_map stage_e.test_scene_match stage_e.test_ui_context
PYTHONPATH=backend python3 -B docs/batch3/round28-map/measure.py
```

本次独立工位没有复制依赖。测试时把 ts_preflight._HELPER 指向主工位已有的固定编译器入口，先逐字节比过两个工位的 ts_preflight、action_map、ui_context、edit_spans 四份 cjs。公开的 36 份样本也与仓库 87f4447 快照逐字相同。

[对照脚本](measure.py) 人工指定 11 对现有文案及第二处开标签所在行，固定第一处为实际 options 候选。两组使用相同的 surface_author._window、connected=True 和语法槽。按文件独立解析，预先合并所有 TS、TSX 文件的槽表。检查旧窗口原文前缀、每个原编号及其可见行在新窗口中全部保留。两档合计 22 次检查通过。

|源码预算|第二处文案可见，旧→新|第二处开标签行有可编辑编号，旧→新|11 次窗口合计估算，旧→新|
|---|---|---|---|
|900|2→7|2→6|8220→8805|
|1660|2→9|2→7|9967→11266|

预算沿用 action_map._pack 的源码计量。右列用 _cost 计入显示窗口中的标题和行号，因此单个窗口可能超过源码预算。完整请求仍由原 _ask 闸门校验。以上是已知公开样本上的静态召回，人工固定了第一处目标。未运行模型、盲测、独审或验收，不据此推断端到端成功率。

在 1660 档，动态隐藏的上级区域使「说说我的想法」未通过 ui_context 核对，「搜索工作台」输入框超出追加额度。「发送」「历史」可见，但其开标签行重复，保留原有拒绝编号的保护。

## 接入与撤回

只在新协议的 guided_author.plan 已选定 scene 后、传给 surface_author.plan 前用 `scene = source_map.connect(files, scene, wish)`。调用方可在一次 guided_author.plan 外包 `ts_preflight.inspection_scope()`，复用同次解析。此分支未改接线，旧版重放保持原样。

两个名称都须在原话里出现，通过 scene_match 的否定与歧义筛选，并在 ui_context 可见文案中各自唯一。只考虑同组件、原事件关联的显示区域和一跳传参关系。追加第二处本体与少量关联声明或列表，最多三段，额外源码预算 360，排在原片段之后。它不能证明运行时分支必然可达。无匹配、解析失败或超限时沿用原场景。撤回时先停止新协议接线，再撤销本次提交。

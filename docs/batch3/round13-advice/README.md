# 第十三轮 · 本地讨论建议

基于 `74277b6`。本轮只交付 `stage_e.deliberation_advice.advise(text, options, evidence, selected=None)` 及其测试。函数只读传入的文字，不访问文件、网络或模型。接口接入、权限、原件、撤回和结果追踪由调用方负责。未进行整机验收或独立签署。

## 使用约定

- 传入 1 至 1024 字的原话、最多 8 个明确且互不重复的候选名称和最多 64 条仍有效的材料。材料包含 `id`、`option`、`position`、`text`、`source`。`position` 由提供材料的人指定为 `support` 或 `challenge`。选定后传入候选原名，没选时用 `None`。撤回材料后由调用方剔除相应记录，再调用同一函数。
- `focus` 和 `constraints` 截取原话中的连续片段。中文关键词和标点只能辅助定位，可能漏掉口语、否定或一句中并列的条件。界面需保留原话供核对。明确的二选一句式可返回 `proposals`，经用户确认加入后才进入 `candidates`。这些内容均不产生授权。
- 每个选项分别统计支持与反对的来源。来源标签按 Unicode NFKC、大小写折叠、首尾及重复空白归一。同一标签在同一侧计一次，两侧都有时各计一次。空白及常见未知标签不计数。标签相同不一定是同一份材料，标签不同也不能证明相互独立。未核验材料真伪、质量、引用关系或实际可用性。
- 有来源的正反材料并存即 `conflict=true`。两方可能只是在谈不同的条件。`suggestion` 优先提醒已选方向的反例、分歧和缺失来源。`question` 提示哪些条件值得核实，`reopen` 提醒什么变化值得重议。费用、时间、风险、长期投入等关键词只用于提出问题。没有证据时不推定研究结论，没有打分、自动选择、执行或费用。

## 复核

用仓库后端 Python 环境从根目录运行以下命令。原始结果见 [checks.log](checks.log)。测试使用临时构造的输入，覆盖同源冲突、缺少出处、撤回后重算、反证不被多数支持淹没、口语歧义和边界值。

```sh
python3 scripts/structural_gate.py backend/stage_e/deliberation_advice.py backend/stage_e/test_deliberation_advice.py
PYTHONPATH=backend python3 -m unittest -v stage_e.test_deliberation_advice
```

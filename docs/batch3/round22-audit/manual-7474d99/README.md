# 7474d99 人工修复独立验收

ZIP 摘要 429e7f54885a4f47e938544f6c1aff34001c7059de250d05fad04b64b72f6e6b 符合指定值。独立解压后，在 Chromium 156 下按原题脚本分别新建空演练工作区，三项通过。此处复核的是公开题人工修复，封存首试仍为 0/3。没有发起生产任务、签署或用户签收。

* 第 12 题，390 宽实测收起后，下组和本组标题之间的距离从 1021.75 降至 90.75 CSS 像素。320 宽下空格收起、回车恢复，恢复后无障碍树中 14 名候选顺序未变。另 7 席与 5 位执行成员仍在，可打开项目汇总负责人档案，无写入。见 12/frozen.log 与 roster.log。
* 第 13 题，390 宽检查 13/choices.png。周末去哪对应植物园，周一怎么上班对应坐公交。未选做法未被列作选项结果。两条详情与列表相符。
* 另在 320 宽核实隐藏后只留占位和更新时间。原文标题、已选词和未选词均无法搜出，菜单无标题和已选值，打开隐藏详情仍可回看。确认恢复预览后重新可见。暂停后默认只列标题，明确搜索已选词时显示对应做法，按标题搜索则只列标题。搜索未新增写入。见 confirmed/run.log 与 paused/run.log。
* 第 14 题，1280 宽。普通回车仍换行，Ctrl 加回车进入仅讨论，返回后列表仅 1 条。使用不同临时工作区，Ctrl 加回车与鼠标仅讨论各提交一次相同的两行文本和表情，服务端记录均为开放、版本 1、actionAllowed 为 false，无目标提交。空、全空白与超长均不写入，清空撤销可用。见 14/frozen.log 与 shortcut.log。

补测脚本原始失败记录保留。preview.log 把搜索框中的自填词计为结果，且误以为隐藏后还能按标题检索。privacy/run.log 与 again/run.log 未处理恢复预览的确认弹窗，自动关闭后预览仍隐藏。confirmed.py 区分输入和结果，仅确认本地演练的恢复预览，实际返回 HTTP 200。未修改封存脚本。

## 重跑

D 为父级独审目录，K 为对应解压包 zhan-local 的绝对路径。从新的空目录执行。每份脚本使用独立的临时数据。

```bash
unset PYTHONPATH
for i in 12 13 14;do
  (cd "$D/blind$i" && sha256sum -c SHA256SUMS)
  mkdir "$i"
  (cd "$i" && python3 -B "$D/blind$i/check.py" "$K")
done
for t in roster shortcut confirmed paused;do
  mkdir "$t"
  (cd "$t" && python3 -B "$D/manual-7474d99/$t.py" "$K")
done
```

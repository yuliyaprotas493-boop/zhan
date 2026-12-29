# 首轮独验 a0a81abd

**正常路径在打开工程前中断。** [初次记录](candidate-a0a81abd.partial.json)只到首次核对。原先[冻结的第二条](README.md#候选可观察条件)要求提交前能看清办理和停止方式。确认页解释了会继续办理的范围，未说明交办后用户怎样停止。暂不能据此核实该包的实际发单、交付、下载和重开。

## 浏览器实况

使用 Chromium 1280 × 844，沿用[两份公开材料](materials.json)。先登记一张额度的工程并返回个人空间，再保存原话。选择“仅讨论”后原话完整，有“交给工程”“先选本机文字工程，核对后再交办。”重新打开原话，仍有该入口。两个页面均未在默认视图展示旧版的截断引文和动机追问。此时工程内仍为 0 单。

点“交给工程”再选“首次使用 · 找到成员名册”，工程列表与预览均为 HTTP 200。核对页显示完整原话及替换内容，命中 README.md 一处，工单当前剩余 1 张，本次占 1 张，交办后剩余 0 张。页面上两个程序的公开身份、文件清单及展开后的文件摘要与登记相符。末尾原文如下。

> 确认后会打开「首次使用 · 找到成员名册」，新开 1 张工单并自动办理。工程里其他已授权的工作也可能继续。

下方为“取消”“打开并交办”。页面中没有交办后的停止方法。脚本在首次核对时保留现场并退出，没有点击“打开并交办”。这两次选择和一次展开文件摘要均为核查步骤，不能据此认定正式交办已完成或点击计数达标。

## 无匹配场景

[另一轮记录](no-match-a0a81abd.json)使用全新临时目录和相同两份原件。测试句为“把「首次使用名册索引」改成「成员名册」。”。先独立查明原件中均无该词。工程列表 HTTP 200，预览 HTTP 409。页面提示“开项原件里找不到这段文字。请核对原词、空格和大小写。”，只提供“返回”。返回后原话仍在，未触发打开工程请求。退出后上限 1 张、0 单。输入目录、工程原件与对照原件的全部字节均保持不变。

## 复跑

[候选脚本](../../../../../scripts/test_zhan_idea_commission_candidate_qa.py)读取同一[旧版记录](baseline-e3d4bec0.json)，在空临时 HOME 中运行已解压安装版，逐文件对照原始 ZIP。仅使用本机临时数据，不签收。两次调用独立，先等第一轮退出再运行第二轮。正常路径触及停止提示断言时，脚本退出非零，并保留带 .partial.json 后缀的现场。复跑时请使用新文件名。

```sh
source /workspace/scratch/envz
export PYTHONPATH="$PWD/backend"
D=docs/batch3/maintenance/ZM-10/acceptance
REV=a0a81abd7b5667315af50ee792fcd69ea3a8a120
SHA=e435ed3dfaa6ebebb8b81868db2c7b9ef555068329b3f392dd4cbd003f56a659
APP=/opt/zhan-history/site-10/zhan-project-a0a81abd/zhan-project/start.py
TEST=scripts/test_zhan_idea_commission_candidate_qa.py
nice -n 5 python -B /opt/zhan-history/site-09/childwatch.py python -B \
    "$TEST" "$APP" "$REV" "$SHA" "$D/first-repeat.json"
nice -n 5 python -B /opt/zhan-history/site-09/childwatch.py python -B \
    "$TEST" "$APP" "$REV" "$SHA" "$D/first-repeat-no-match.json" --no-match
```

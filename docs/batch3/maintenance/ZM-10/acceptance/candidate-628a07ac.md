# 628a07ac 安装版复测

在 Chromium 156.0.8078.79，1280 × 844 下串行运行两轮。每轮使用新临时 HOME，在启动前逐文件核对安装包。[原始材料](materials.json)、[判据与旧版数据](README.md)和[候选脚本](../../../../../scripts/test_zhan_idea_commission_candidate_qa.py)保持原样。保留[最初的停止提示缺口](candidate-a0a81abd.md)和[上一轮复验](candidate-a93db02d.md)。

## 从原话直接交办

[正常路径记录](candidate-628a07ac.json)显示，从已打开的原话详情到建立工单，实际点“交给工程”→“首次使用 · 找到成员名册”→“打开并交办”，**3 次点击，含 1 次确认，未重选原话**。旧版为 6 次点击，含 2 次确认，重选 1 次。

- “仅讨论”后仍是 0 单。默认可见整句原话，未出现原来的动机追问。为检查已保存的入口，另从工作台重开原话。先选同一工程展开文件摘要并取消，原话、原件和 1 张可用额度均保留。重开详情、展开摘要与取消的核查点击单独记录。
- 确认页列出两岗公开身份、两份材料、README.md 命中 1 处、新开占 1 张和余 0 张，以及“暂停派工”“继续办理”的位置和作用。只有一次打开并交办请求。进入任务 g-bad7fc9105 时进度 20%，约 19.4 秒后可下载，无需刷新或重新派工。该耗时只代表本次观察。
- 三个下载请求均为 HTTP 200。用登记时的独审公钥核验，独审包所含修改前后文件与另行下载的一致。完整试用包与旧包同一摘要。修改只涉及 README.md 第 11 行的指定句，结果 25,257 字节，对照文件 1,859 字节未变。两份文件逐字节符合预期，输入目录、工程样本与独立对照原件均无变化。
- 退出后用原临时目录重启应用，从“已交办（1）”里的原话点“查看讨论”“核对原工程”“打开原单”，自动定位到 g-bad7fc9105。原工单文件摘要一致，额度上限 1 张，最终仅这张 completed 工单，剩余 0 张，模型调用为零，未签收或请求复用。

## 无命中

[独立复测记录](no-match-628a07ac.json)中，“首次使用名册索引”在两份原件均未出现。预览 HTTP 409，页面显示“开项原件里找不到这段文字。请核对原词、空格和大小写。”，没有“打开并交办”按钮。点“返回”后原话仍在，未发出开单请求。退出后上限 1 张、0 单，三个目录的文件均与原件一致。

两轮脚本退出码均为 0。本轮只验证一个已登记本机文字工程的上述两条路径，未测试普通委托工程、暂停恢复、并发和撤权。

## 复跑

使用并列的安装包 ZIP 与解压目录。在仓库根目录分别运行以下命令，每次换用新的输出文件名。

```sh
source /workspace/scratch/envz
export PYTHONPATH="$PWD/backend"
D=docs/batch3/maintenance/ZM-10/acceptance
REV=628a07ac24ac2558d1f4a119271c91c53af350e4
SHA=bfe76dc10b0a4296d933712ff88000e8e7618a3e6014214d5f073bddbb3060ce
APP=/opt/zhan-history/site-10/zhan-project-628a07ac/zhan-project/start.py
TEST=scripts/test_zhan_idea_commission_candidate_qa.py
nice -n 7 python -B /opt/zhan-history/site-09/childwatch.py python -B \
    "$TEST" "$APP" "$REV" "$SHA" "$D/628a07ac-repeat.json"
nice -n 7 python -B /opt/zhan-history/site-09/childwatch.py python -B \
    "$TEST" "$APP" "$REV" "$SHA" "$D/628a07ac-repeat-no-match.json" --no-match
```

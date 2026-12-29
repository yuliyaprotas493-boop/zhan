# 3c5580cf 发布候选增量复验

**在个人页等到“有回件”后，才打开原单核验下载。** g-f74754dec5 是本轮临时身份新建的唯一一单。使用[冻结条件](../criteria.md)及上一轮完全相同的[浏览器脚本](../relay.py)和[复算脚本](../recompute.py)。没有使用实际成员项目或操作用户签收。

## 安装包差异

[两份 ZIP 比对输出](package-comparison.log)记录原始包和文件摘要。[比对脚本](compare_packages.py)按成员路径比较完整解压字节、外部属性和清单。与[5e6f8ae6](../candidate-5e6f8ae6/README.md)相比，两包均含 259 个不同路径，258 项清单摘要分别全部核准。没有增删或外部属性变化，257 个文件逐字节一致。仅 README.md 和 manifest.json 两个文件变化。清单变化只涉及 revision 和 README.md 的 SHA-256。新说明区分普通返回、本机文字修订续办和普通受托项目的回件接收，写明暂时无法核对时的重试和手动入口。

## 本版实测

Chromium 156.0.8078.79，390 × 844 触控模拟，全新临时 HOME。见[完整记录](result.json)、[实包运行输出](browser.log)、[实际测试复核日志](fixture-check.json)及[离线复算结果](recompute.log)。

1. [核对原话](01-preview.png)后交办[唯一工单](02-progress.png)。[返回确认](03-offer.png)保留普通停办选项。只选择“返回并接收回件”。本次授权明确为 1 张未办结的已交办工单，预览与提交均有 relay=true。
2. [个人页等待作者](04-author.png)。临时工程作者另行领取，修改中文状态和说明，英文文件不变，交回整个三文件目录。没有再次打开项目，应用生成试件，原话旁出现[等待独审](05-review.png)。独立的测试复核目录按原件复原，逐字节核对三份文件、金额和中英文编号，全部一致后才执行一次隔离测试决议，产生 5 份测试回执。
3. 任务、完整性和自动交付核对均为 true，报告为 PASS。个人页[显示有回件](06-delivered.png)时工单已 completed，之前没有 reopen 请求。共记录 6 次 HTTP 200 进度读取，依次为 working、working、queued、两次 blocked=1 且关联暂空、returned。**过程中一度无法核对，随后自动恢复。** 本轮没有手动刷新或重试，未测各次重试的精确时距。
4. 到此才点“核对原工程”→“打开原单”。原工程身份、文件和额度与开项相符，剩余 0 张。自动定位同一单，[下载](07-downloads.png)试用源码、修改前后文件和独审核对包。用开项时的复核公钥验签，核对 5 份测试回执、2 份改动和 3 份完整文件，离线复原后摘要与试件一致。完整试用 ZIP 与 5e6f8ae6 同为 `e12f6d4ab01ea86bf6873220c221a658731686a35b69a4c67111ee3648c16fb0`。原件、单据摘要和自动核对报告在下载后均无改变。

本次只复测一个普通受托工程接收回件的第一轮正常路径，未重跑 ZM-12 普通返回回归，也未覆盖多工程、退回第二轮、停办迟到回件、撤权、同版本冷重启、换包或 ZM-11 名册改动。主工作台模型调用 0，无模型审查、外部付费操作、用户签收或复用请求。测试回执只属于本轮临时夹具。私有目录和生成的下载包在退出后清理，保留实际摘要、比较日志和截图。

## 复跑

从仓库根目录执行，输出使用未占用的新目录，安装包 ZIP 与解压目录并列。

```sh
source /workspace/scratch/envz
D=docs/batch3/maintenance/ZM-13/acceptance
C="$D/candidate-3c5580cf"
R=/opt/zhan-history/site-10
APP="$R/zhan-project-3c5580cf/zhan-project/start.py"
REV=3c5580cf8ccd81fd7c6495ae592da3de5cce5c66
SHA=4010d58d603b6763c0de0d4c6cab77b93e829af3d9db7010bfe0a8c3c5e5bdd5
(cd "$C" && sha256sum -c SHA256SUMS)
nice -n 8 python -B /opt/zhan-history/site-09/childwatch.py python -B \
    "$C/compare_packages.py" "$R/zhan-project-5e6f8ae6/zhan-project-5e6f8ae6.zip" \
    "$R/zhan-project-3c5580cf/zhan-project-3c5580cf.zip"
nice -n 8 python -B /opt/zhan-history/site-09/childwatch.py python -B \
    "$D/relay.py" "$APP" "$D/repeat-3c5580cf" "$REV" "$SHA"
nice -n 8 python -B /opt/zhan-history/site-09/childwatch.py python -B "$D/recompute.py" "$C"
```

# ZM-02 从空成果页找回想法

[原话](frozen/wish.txt)和[判据](frozen/criteria.md)仅覆盖有讨论、无成果的项目。用户在成果首屏能直接看到「查看全部想法」，点一次即看见两条原题，无需猜关键词、展开菜单或再输入。先在 `24f9fc39` 的独立工作树用 `fc80a0c6` 保留原交件。原 [SHA256SUMS](frozen/SHA256SUMS) 的七项全部核对一致，清单本身的 SHA-256 为 `e3aa5bcadb986bf008d911098d5b2821081a5d4abb2c431f8312db00d9100436`。

## 原版实测

- Linux 项目包 `24f9fc391e8ec0e8e70b1a459df42c98e4830853`，ZIP SHA-256 为 `dade81233189e78c9267ef5aa2af3f2aea4457db6a34316813cdbec9c6129b0c`。包内检查得到 238 个文件，清单摘要 `36fdff6a01816ad2a1347d46a108ea3cdc5e9ce33453a481a097d52fc72bd76d`。
- Chromium 156.0.8078.79，1280 × 844。[两条原题](baseline/frozen/01-ideas.png)确已写入，两次请求均为 HTTP 200 且 `actionAllowed=false`，未生成工单。[空成果页](baseline/frozen/02-empty.png)显示 0 项，提示使用菜单按原话搜索，只有「回到任务」可选。冻结脚本第 46 行断言失败，退出码 1。[本次失败](baseline/frozen/FAIL.txt)与[首次失败](frozen/evidence/FAIL.txt)字节相同。
- 相较[首次想法页](frozen/evidence/01-ideas.png)及[首次空成果页](frozen/evidence/02-empty.png)，搜索占位、分组计数和审查提示已有变化。两次均在数据成功载入后确认缺少入口。连接、页面加载、写入失败或脚本异常均不得算作这一缺陷。

## 额外交互判据

另用两条不同标题，通过「仅讨论」真实写入并核对返回的原文和执行权限。在想法页先用「木版画」筛到一条，再去看空成果页。先前的筛选不应使「全部想法」只剩一条。原始判据所要求的路径仍单独运行，无须先筛选。

- 320 × 568、390 × 844 触控模拟和 1280 × 844 桌面分别检查。首屏入口文字与可访问名称明确，未被裁切或遮住，页面无横向溢出。触屏轻点一次，桌面 Tab 可达、Enter 一次即可进入。
- 回到完整列表后核对筛选词已空、两条标题都可见，分别打开原讨论再返回。再次进入成果页还能用原有的「回到任务」。整个路径除本机连接、两次「仅讨论」外，不应新增写请求或工单。
- 原版无入口时仍检查原有「回到任务」，将入口后的步骤保留为未测。未涉及实体手机、系统输入法、无讨论项目或已有成果项目。本地浏览器实验只提供可观察事实，不能充当跨家族审阅决定或本人签收。

## 复跑

在本目录下执行。将 `KIT` 指向经核对的独立解包目录，`OUT` 指向新的私有证据目录。两条浏览器命令分别运行，原版预期各以 1 退出，需核对具体失败位置。

```sh
source /workspace/scratch/envz
umask 077
mkdir -m 700 "$OUT"
export TMPDIR="$OUT"
(cd frozen && sha256sum -c SHA256SUMS)
python -IB "$KIT/start.py" check
python -B /opt/zhan-history/site-09/childwatch.py python -B replay.py "$KIT" "$OUT/frozen"
python -B /opt/zhan-history/site-09/childwatch.py python -B extra.py "$KIT" "$OUT/extra"
```

[包装脚本](replay.py)只在进程内替换旧版 `localui.session`，以仓库 `scripts/test_zhan_project_kit.py` 的 `serve` 和 `connected` 通过一次性链接接入。两次同地址讨论保存单独放行，其余请求沿用本机限制。原 [check.py](frozen/check.py) 与 [localui.py](frozen/localui.py) 字节不动。[补充测试](extra.py)每个尺寸另开临时数据目录，使用同一个包及相同的写入限制。所有测试均只使用临时源文件和临时测试身份，不签发决定。

补充脚本初调时按占位文本定位筛选框超时，改用当前页面的搜索框角色和可访问名称后重跑。首次超时未计为产品失败。

## 补测结果

| 视口 | 筛选后剩余 | 成果页可见入口 | 回到任务 |
|---|---:|---:|---|
| [320 × 568](baseline/extra/320.json) | [1 条](baseline/extra/320-filter.png) | [0 个](baseline/extra/320-empty.png) | 成功 |
| [390 × 844](baseline/extra/390.json) | [1 条](baseline/extra/390-filter.png) | [0 个](baseline/extra/390-empty.png) | 成功 |
| [1280 × 844](baseline/extra/1280.json) | [1 条](baseline/extra/1280-filter.png) | [0 个](baseline/extra/1280-empty.png) | 成功 |

三次都已保存两条讨论，返回码均为 200，无工单。脚本因三个尺寸均缺少入口而退出 1。入口的点按、按键、筛选重置和进入原讨论仍待候选复验。JSON 的 interaction 记录计划使用的方式。

[第一版试用记录](trial-53a9d035/README.md)保留候选复原与回退、原检查结果、补测的两次手势偏差及修正后的三尺寸实测、审阅预算预检。

第一版独审只运行一次。模型原文为「无法判断」，依据超过协议上限，原程序没有封存正式结论。[原始请求、回执和独立复算](trial-53a9d035/README.md#受托程序未能封存本轮结论)均已保留。未获批准，未重发，未代签收。

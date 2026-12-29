# 5e6f8ae6　同包 ZM-12 普通返回回归

**普通返回仍停止办理。** 与[明确选择接收回件](../candidate-5e6f8ae6/README.md)串行，使用独立的空白临时 HOME、普通受托工程和一张额度。安装包为 5e6f8ae6e54ce959a4ae97f2dbac5de119d4a513，ZIP SHA-256 为 `989741295bdd14400b78342f028ff1e94523b31752ca1fa7b951cfaeea0c819a`，不含 ZM-11 名册改动。Chromium 156.0.8078.79，390 × 844 触控模拟。

[实测数据](result.json)　[首轮浏览器输出](browser.log)　[与 399c0a9a 实测的逐项对照](recompute.log)

| g-815858a3f2 第 1 轮的实际阶段 | 个人空间 | 详情 |
| --- | --- | --- |
| 等待工程作者 | 等待工程作者交回，你暂时无需操作。 | [卡片](author-card.png) / [原话](author-idea.png) |
| 工程回件待核对，暂无试件 | 工程作者已交回，请打开原单继续核对。 | [卡片](submitted-card.png) / [原话](submitted-idea.png) |
| 用户打开原单后才生成试件 | 修改已送审，等待独审员审查。你暂时无需操作。 | [卡片](review-card.png) / [原话](review-idea.png) |

交回后 18 秒观察窗内未记录到个人页进度自动读取，重载个人页一次后确认了已交回状态。期间未自动打开项目。不能依据本轮断言原话在不接收回件的情况下总能实时刷新。当前脚本没有为此新增授权。

[断开一次进度读取](offline.png)，提示暂时无法核对、请勿重复交办。恢复后仍为[同一原单](restored-idea.png)，没有试件。用户点“核对原工程”再点“打开原单”才继续。两次主动重开均定位该单，剩余 0 张，模型调用 0。试件原话和修改摘要与本次提交一致。另核实[暂停派工](pause-idea.png)显示需进工程查看，[改写原话](old-idea.png)注明旧单，[撤权](revoked.png)后不能打开原关联。开项不扣单，只交办一次。未签署独审或签收。

应用本身的 view=progress 读取成功，第一次核对时浏览器上下文附加的两个独立 GET 返回 403，与旧测试分开处理。没有用附加请求证明应用行为或尝试替代权限。

## 重跑方式

使用原始 ZM-12 测试提交 `7fb87650a9395e6dcc81cece0254158060a00ac8` 中的 progress.py 与 criteria.md，未修改一字。首次把脚本直接放进过浅的临时目录，因原脚本按目录深度定位依赖，[导入中断](import-diagnostic.log)，未启动浏览器。随后保留完整原目录层级，正常运行。脚本 SHA-256 为 `bb3a8f81626b23c64ac4c5c5277f08f0d7f312154bd4866701f8b35ac95a2d05`。

```sh
source /workspace/scratch/envz
export PYTHONPATH="$PWD/backend:$PWD/scripts"
D=docs/batch3/maintenance/ZM-13/acceptance
S=docs/batch3/maintenance/ZM-12/acceptance
T="$(mktemp -d)/$S"
mkdir -p "$T"
for file in progress.py criteria.md
do
  git show "7fb87650a9395e6dcc81cece0254158060a00ac8:$S/$file" >"$T/$file"
done
APP=/opt/zhan-history/site-10/zhan-project-5e6f8ae6/zhan-project/start.py
REV=5e6f8ae6e54ce959a4ae97f2dbac5de119d4a513
SHA=989741295bdd14400b78342f028ff1e94523b31752ca1fa7b951cfaeea0c819a
nice -n 8 python -B /opt/zhan-history/site-09/childwatch.py python -B \
    "$T/progress.py" "$APP" "$D/repeat-progress" "$REV" "$SHA"
nice -n 8 python -B /opt/zhan-history/site-09/childwatch.py python -B \
    "$D/progress_results.py" "$D/progress-5e6f8ae6/result.json"
```

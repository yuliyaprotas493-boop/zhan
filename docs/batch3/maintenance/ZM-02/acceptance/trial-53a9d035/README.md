# ZM-02 第一版独立复原与实测

工单 `g-2b33e44271`，第 1 轮，试用摘要 `53a9d035b48eb5527c91aec8510cfeec48f44d73a995b652a6a0fcb2a45bf3a3`。GPT 系操作员只做复原、功能核对和程序监督。独审决定由本单受托的 Qwen3-4B 程序作出，用户保留最终签收权。

## 交回件与回退

1. 从 `git archive 24f9fc39 src/stage-e-genui/v9` 另取 44 份原件。以原版 24f9fc39 启动器的 `inspect` 在新目录复原本轮内容。[返回原文](inspect.json)的用户问题与[原话](../frozen/wish.txt)相同，忽略文件末尾换行。只核对本轮试用，未改动业务项目。
2. [独立清点](inventory.txt)对照两个 Git 树的文件名和全部内容，44 份复原件与 `39940691094d2838c5a2c5b16289a14afe55d377` 的 V9 原件逐字节一致。该提交父版本为 24f9fc39，整仓仅 `src/stage-e-genui/v9/SpaceViews.tsx` 增 4 行删 1 行。保留原有 `m.discussions` 条件和「回到任务」入口，改为跳转已有列表并收起展开项。原有想法列表也使用该导航，见 `Wishes.tsx`。未扩大讨论权限。
3. 从两提交生成 `git diff --full-index` 补丁，分别在原件和复原件副本执行 `git apply --check`、`git apply`，逆向加 `-R`。两边均逐字节还原。此处检验 Git 生成的等效补丁，正式交付下载的补丁尚待工作台核对。以原版的 src、tsconfig.json、package.json、vite.stage-e-genui.config.ts、stage-e-genui.html 加上复原件或逆向副本分别构建。只读挂载已有依赖，执行 `node node_modules/vite/bin/vite.js build --config vite.stage-e-genui.config.ts`。[复原件](build.log)和[逆向副本](rollback-build.log)生成的 HTML、JS、CSS 分别与候选和原版项目包完全相同。
4. 候选 ZIP SHA-256 为 `f61bcb98a90948ffdeb6ee817548bdf31f5a93192e841db23b2d55c42619ef68`，核对后独立解压。原版 ZIP 及版本见[基线](../README.md)。两包各含 237 项与清单，除清单与前端构建目录外 234 项相同。初次清点脚本去掉清单后仍用 238 作为期望值，修正计数后核对全部摘要。[核对脚本](../check_53a9d035.py)可对留存的实验目录及原版项目包执行只读复算。
5. [原版回退重跑](rollback.txt)在冻结脚本第 46 行失败。[原版成果页](rollback/02-empty.png)、[原版想法列表](rollback/01-ideas.png)和[失败文本](rollback/FAIL.txt)均与本次维护基线逐字节相同。

## 浏览器证据与测试偏差

用 Bubblewrap 新建挂载、网络和进程命名空间，清空环境，仅有回环网络。浏览器实验只读挂载测试脚本、相应正式包和运行依赖，使用临时 HOME、临时项目及专用输出目录，不挂载工作树、业务数据或审阅身份。首次准备回退环境时遗漏 Chromium 系统配置目录，浏览器未能启动。只读加入 `/etc/chromium.d` 后重跑，未计为产品失败。

[冻结脚本](frozen.txt)退出 0。正式包启动方式见[复跑说明](../README.md)。[两条原题](frozen/01-ideas.png)保存成功，[空成果页](frozen/02-empty.png)首屏入口单击一次显示[完整列表](frozen/03-return.png)，不需要菜单、搜索或输入。

[初次补测](first-extra/extra.txt)在 320 × 568 上已完成[筛选](first-extra/extra/320-filter.png)、[查看空成果](first-extra/extra/320-empty.png)、[轻点一次显示全部](first-extra/extra/320-all.png)。之后脚本把想法行的单击展开误当作打开讨论，等待详情标题超时。页面快照明确提示“双击查看原话和后续记录。”，与原版 `Wishes.tsx` 及已有导航测试一致。仅将打开列表项的动作改为触屏连点两次或鼠标双击，入口仍只允许一次激活。保留首次报错，冻结原脚本及其他断言均未改动。

[第二次补测](second-extra/extra.txt)用两次 `row.tap()`，页面仍停在完整列表。两次重新定位之间的实际耗时未记录，不能断言原因。两份错误记录仅去除行尾空格。基线 `useMuseV9State.ts` 的 `handleCardTap` 要求同一条目在 280 毫秒内连点两次。最终补测改用同一屏幕坐标的两次触控，并由被动事件监听记录可信点击的时间差，不修改页面状态或计时。一次触发「查看全部想法」的步骤未变。这两次偏差都发生在已回到完整列表之后。

[隔离启动方式](isolated-browser.sh)使用的实验根目录为 `LAB`，不含业务数据。将冻结资料和测试脚本按仓库相对路径放入 `LAB/run`，在其中的 scripts 下另放本地 childwatch.py。输出放在 `LAB/output` 下的全新目录。项目包 `KIT` 仅只读挂载，复跑示例为

```sh
bash isolated-browser.sh "$LAB" "$KIT" python -B /run/scripts/childwatch.py python -B replay.py /kit /out/frozen
bash isolated-browser.sh "$LAB" "$KIT" python -B /run/scripts/childwatch.py python -B extra.py /kit /out/extra
```

[最终补测](extra.txt)退出 0。两条新标题用「仅讨论」写入，各次 HTTP 200、无工单。先筛到一条，进入空成果页，入口完整可见、未遮挡。激活后筛选词为空，列表两条标题均可见。两条讨论均可打开、返回，原「回到任务」也可用。未测实体设备、无讨论或有成果的情况。

| 视口及原始记录 | 成果首屏及入口像素尺寸 | 恢复全部 | 打开两条讨论 |
|---|---|---|---|
| [320 × 568](extra/320.json) | [246 × 36](extra/320-empty.png) | [一次触控](extra/320-all.png) | 双击间隔分别为 43.6、35.9 毫秒 |
| [390 × 844](extra/390.json) | [316 × 36](extra/390-empty.png) | [一次触控](extra/390-all.png) | 双击间隔分别为 111.4、218.6 毫秒 |
| [1280 × 844](extra/1280.json) | [356 × 36](extra/1280-empty.png) | [Tab 聚焦后 Enter 一次](extra/1280-all.png) | 鼠标双击 |

## 审阅预算预检

本单仅用原版项目包、原身份、同一试用目录核对[计划](plan.json)。[判据及实测](checks.txt)配套八份日志，依次为 inspect.json、inventory.txt、rollback.txt、frozen.txt、extra.txt、extra/320.json、extra/390.json、extra/1280.json。记录方法为「工单独立复原，44份原件逐项核对，Git补丁正反应用并重建对照两版包。Chromium重跑冻结脚本，三尺寸核对触控或键盘、旧筛选、讨论打开和回到任务。」

预检覆盖 SpaceViews.tsx 全部 5 行增删，计划调用 1 次，合计至多 4096 词元，包含至多 256 输出词元，付费上限 0。预检不触发推理，也不产生独审决定。

## 受托程序未能封存本轮结论

**第一版没有取得独审批准。** 2026-12-28 20:37:12 UTC 使用原版 24f9fc39、原身份、上列八份日志、原检查与方法，只启动一次本机 Qwen3-4B，参数为 `judge --limit 1 --token-limit 4096 --wait 180`，引擎指纹见[计划](plan.json)。未追加联合复核或重试，未用手工结论。独审端 20:51:13 UTC 写入[回执](judge/1.json)和[报错](judge/progress.txt)，[进程退出 1](judge/exit.txt)，[标准输出](judge/stdout.txt)为空。

- [实际请求](judge/plan.json)与原话、[判据与实测](checks.txt)、本单试用补丁逐字一致。试用补丁 SHA-256 为 `f8ad772bc985682a35e1dd09e5dcd66d462e64d230dd2ba93424eb64405654b3`。另取本单已封存的试用原件，核对原件摘要与试用编号，再取其中的正式补丁在临时目录正反应用，两向都与对应的 44 份文件相同。此补丁与先前 Git 自行生成补丁的头部格式不同。
- 模型实际收到“320、390触控一次或1280键盘Enter一次都清空旧筛选，显示两条”的观察。受托程序输入含完整补丁与观察摘要，没有附带截图或整个列表组件源码。模型的反例是触控、键盘返回时可能残留筛选。三份浏览器记录均显示 `filter` 为“木版画”、`unfiltered` 为真，说明本次尺寸和路径下没有复现这个反例。操作员不据此改判。
- 原始返回写“无法判断”。协议要求依据和反例各为 4 至 100 个字符。按原程序的字符串长度计算，依据有 106 字，反例有 39 字。用原包的 `_review` 在只读隔离环境对同份请求与返回[复算](judge/protocol.txt)，得到相同拒绝信息。未裁切原文、改写判据、补写完成标记或绕过限制。
- [独立复算](judge/verified.txt)核对调用 1 次，输入 766，输出 110，共 876 词元，回执报告 780033 毫秒。该计时包含本机后处理和资产核对。已有原始返回，程序在校验答复时停止，不能凭用时判定为推理超时。付费上限 0。原始请求和回执已按字节保存。运行 `python -B ../verify_53a9d035.py` 只读复核输入、输出摘要、字符数、用量和三尺寸记录，无需身份或模型。
- 现场没有 `complete`、`trial.decision`、`trial.evidence`，没有生成可用的签署结论，不能当作正常核账完成的“证据不足”。本轮保持未封存状态，禁止重发。未进入实际写入回执核准，无用户签收、交付下载或部署结论。

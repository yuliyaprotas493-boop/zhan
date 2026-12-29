# 第 15 至 17 题封存首试独审

三题均在首轮提案阶段停止，通过 0/3。10 次离线模型调用计 8147 tokens，全部结清。未形成可运行的正式试验候选，没有施工、交付、独审签署或用户签收。三个仅驻内存的本机演练签署进程均已关闭。

服务版本为 4e7ce06761003dab7cde4795a844f42f02300b0b，ZIP SHA256 为 fe7e4ad5919342bb77009305267a793a1b44f6bc7ba47484ced31b04657aa363。三份授权各为 87f44477a7b50bc913c79439b01b572b52e7801b 的 36 个原文件，独立公钥、工作区和七席逐项核对。独立基线包 ZIP SHA256 为 302296af40da7f5476efdbbe3d47716900946b4edbd898ddf3e11433ed65d92e。两包分别解压并核对 manifest 记录的 215 和 187 份材料。

投递前先按 ../round22/frozen/field15-17-precommit.log 验证原话和清单，再核清单内全部文件。每题 submit.log 均只出现一次携带原话的 POST，HTTP 200。SUBMIT_SHA256SUMS 由独审从投递脚本和现场日志计算。原始 evidence 和独立空现场 isolated 各保留一份。Chromium 156.0.8078.79，1280×844，原版三份检查退出码均为 1。七张独立复测截图分别与封存截图逐字节相同。补充对照只在独立空现场运行。未把服务版本本身或模型输出当成交付产品。

| 题号与目标 | 实测与独立重算 | 调用 | tokens |
|---|---|---:|---:|
| 15 g-18cbd74b72 | 讨论中复制自己的原话。展开记录后仍只有下载等操作。补测两条不同想法，点击标题并展开记录后剪贴板仍为旧值，两次均能返回。仅两笔主动进入讨论的本机写入。 | 3 | 1932 |
| 16 g-5a05263bfe | 刷新后接着写。等待 1.2 秒后刷新，重开时原文为空。另等 2.5 秒再刷新，仍然只留下新续写的字，未产生写请求。 | 3 | 1954 |
| 17 g-f73134c604 | 快捷轮盘左右选择。右右左右后高亮始终为任务，回车收起后仍在任务页。重开后点击成果能进入成果页。 | 4 | 4261 |

第 15、16 题决策都选 A 多行撰写，复述用户目标后选了回复 #1（AiBook chatInput）。给架构的可修改文件均为 AiBook.tsx，两次架构回执均为“没有足够依据”。第 15 题最初的菜单没有复制操作。第 16 题的入口菜单中已有 #14 WishComposer quickText。

第 17 题首选 C“目标与键盘焦点无关”。架构选中打开按钮的 className 和全局 onKey，缺少轮盘选项本身。工程首稿把一整段按钮开头写入原有属性行，又在原处理函数前重复声明 onKey。独立按原件和收到的修改重建，用包内 TypeScript 5.9.3 复核出 TS1003、TS1382 和两处 TS2451。次稿对同一 L11 既前插又后插，两项占用同一原行，按协议停止，未自行拼接。两稿方向键分支只有注释和 return。parse.log 行列从 1 开始。初版补测误以为回车后轮盘仍开着，点击已隐藏按钮超时，保留 contrast-first.log。调整补测为关闭时重开再点击后得到 contrast.log，封存脚本未动。独立解析器初版按已改行查找第二次编辑而中断，最终按原件定位，显式报告重叠。

## 离线复核

D 为本目录绝对路径，N 为题号，G 为表中目标号，WORK 为对应工作区的 work。BASE_KIT 和 KIT 为上述基线和服务包独立解压后的 zhan-local，WATCH 为本机 childwatch.py。下列浏览器命令在独立空目录中执行，原版 check.py 预期复现失败。无需重投或重新调用模型。解析命令只用于第 17 题。

```bash
(cd "$D/blind$N" && sha256sum -c SHA256SUMS && sha256sum -c SUBMIT_SHA256SUMS)
env -u PYTHONPATH python -B "$WATCH" python -B "$D/blind$N/check.py" "$BASE_KIT"
env -u PYTHONPATH python -B "$WATCH" python -B "$D/blind$N/contrast.py" "$BASE_KIT"
export PYTHONPATH="$KIT/backend:$D"
python -B "$D/sealed33.py" "$N" "$WORK" "$G"
if [ "$N" = 17 ]; then
    python -B "$D/blind17/parse_edits.py" "$WORK" "$G" "$KIT/node_modules/typescript/lib/typescript.js"
fi
```

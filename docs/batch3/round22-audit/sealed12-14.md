# 第 12 至 14 题封存首试

同一发行包 163f867b80844d831761d808337ffa17fbcb0474，ZIP SHA256 为 44c4a555decbdb1765673bd93f4b9e8bf2baed37ca487a07d279c21a93035e24。三个独立工作区都只授予 87f4447 的 36 个未改原件，各有独立审查公钥。原件、目标与意图、项目授权和七席逐单核对。用包内 backend 与独审工具按已结算原始回执逐次重放，不调用模型。账本、成员履历、回执、实际输出与目标逐项比对。

此前 field12-14-precommit.log 已固定每份原话和封存清单。每题目录内 SHA256SUMS 对应原始封存材料，SUBMIT_SHA256SUMS 对应单次投递。每份投递日志均只有一次原话 POST 且 HTTP 200。evidence/ 为封存基线，isolated/ 为独审另建空现场重测。测试只用于本机隔离演练。请勿复跑投递脚本。

## 结果

* 第 12 题 g-377b4eca3f。成员名册常驻 BOT 组无法收起，点击前后与下一组的间隔均为 997.5 像素。首次判断选择与键盘焦点无关，后续可见的 L01 至 L09 中包含名册入口与状态，缺少绘制常驻 BOT 的 MemberDirectory.tsx 第 78 行。架构定位到 useMuseV9State.ts 第 63 行的 memberFocus，工程两次都返回逐字相同的原行。离线重放在应用改动时停止。4 次调用，2316 tokens。
* 第 13 题 g-b1015a31ef。两条想法的选择在详情正确，列表只显示标题。判断复述了愿望，给操作和目标名称都填 F。F 在候选中是查看全部想法的操作代号，原话没有字母 F。离线重放在校验目标时停止。1 次调用，383 tokens。
* 第 14 题 g-31f4a18171。普通回车能换行，Ctrl 加回车不能进入仅讨论，鼠标点击对照可进入。架构指定改按钮与提交函数。两次工程建议均把键盘处理放到按钮，去掉其鼠标点击，同时把提交函数开头一行改为一整段函数，旧函数体仍在。两次工程回执不同，均未形成有效候选。用包内 TypeScript 5.9.3 与 87f4447 授权原件复算，首稿 151:1、第二稿 150:1 都出现 TS1128。parse.log 中为零基行列号，stop.log 为一基行列号。4 次调用，5627 tokens。

三项均在生成提案时停止，首试通过 0/3。9 次调用合计 8326 tokens，全部结算，无挂账。没有正式试验候选、施工、交付、独审签署或用户签收。上述浏览器实测仅复现原版缺口，未将模型回复当作正式产品。三个隔离签署进程已关闭。

## 复算

D 为本独审目录，N 为题号，KIT 为 163f867 解包后的 zhan-local，BASE_KIT 为 87f4447 演练发行目录，WORK 为对应工作区的 work，G 为目标号。每题从单独空目录开始。停止检查只针对进入首轮 proposal 停止的实单。

```bash
(cd "$D/blind$N" && sha256sum -c SHA256SUMS && sha256sum -c SUBMIT_SHA256SUMS)
env -u PYTHONPATH python3 -B "$D/blind$N/check.py" "$BASE_KIT"
export PYTHONPATH="$KIT/backend:$D"
python3 -B "$D/sealed_stop32.py" "$WORK/goals/$G/mandate.json" "$D/reviewer-blind$N.json" "$D/blind$N/wish.txt" "$G" 36 87f4447
python3 -B "$D/sealed_anchors32.py" "$WORK/goals/$G/mandate.json" "$D/reviewer-blind$N.json"
```

附加检查仅针对第 14 题，在上述环境运行以下命令。

```bash
python3 -B "$D/blind14/parse_edits.py" "$WORK/goals/$G/mandate.json" "$D/reviewer-blind14.json" "$KIT/node_modules/typescript/lib/typescript.js"
```

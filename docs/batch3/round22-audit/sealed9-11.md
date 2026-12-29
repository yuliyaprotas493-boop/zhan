# 第九至十一题独审

冻结包 ffdac9ffc7f74f377a4d0c024e82d28f3bae7ebf，ZIP 5600f25fdbde7555d04b8af270c182417dbaa52a55730f8ed09fbeaf3c75dfc9 已与本地发行件核对。实际服务的授权原件逐项比较 87f4447 的 V9 全部 36 文件。三份原话与门槛均在此前 field9-11-precommit.log 封存，每份只投递一次，原文及现场状态分别见 blindN/wish.txt、submit.log。勿重复执行 submit.py。七席、实际调用、回执原文和金额对照各自独立的授权账本。未改动服务。

## 复测方式

每题在单独空目录执行下列命令。D 为本审查目录，N 为题号，BASE_KIT 指向 87f4447 解压目录 zhan-local。原始封存样本位于 evidence/。独审首次重复时回放用 backend 的同名 queue 模块覆盖 Python 标准库，导致截图写入时报错，见 repeat/。清除 PYTHONPATH 后重测，见 isolated/。前者是独审运行错误，后者用于判定。浏览器只连接独立临时本机演练。

```bash
(cd "$D/blind$N" && sha256sum -c SHA256SUMS && sha256sum -c SUBMIT_SHA256SUMS)
env -u PYTHONPATH python3 -B "$D/blind$N/check.py" "$BASE_KIT"
```

使用冻结版本归档 backend、同版包内 TypeScript 及 docs/batch2/ports.json，分别设置 WORK 为对应 workspace，G 为目标编号，KEY 为下列公开身份。在有 proposal 停止记录时按原始回执逐次离线重放，不再调用模型。

```bash
PYTHONPATH="$HOST/backend:$D" python3 -B "$D/sealed_stop.py" "$WORK/goals/$G/mandate.json" "$KEY" "$D/blind$N/wish.txt" "$G" 36 87f4447
```

9、10 使用 reviewer-blind9.json 与 reviewer-blind10.json。前一轮待命后原签署进程不可用，未重置已授权任务。第十一题在投递前由组织另开空工作区，使用 reviewer-resealed11.json。旧空工作区身份未使用。第三份签署进程在本题独审终局后已销毁。

## 基线与逐题结论

* 9，g-409e4d31db。手机对话里未见清楚的直接返回入口，Esc 可回到全局。核对了截图与无障碍树。第一次复述正确却选 A 多行撰写，第二次选不能确定。两次调用合计 997 tokens，因操作目标不明确而停止。
* 11，g-e7cd6a615c。暂停前后，两个组的标题都无数量，三条想法仍可打开。首次调用理解了分组计数，选 F 查看全部想法，却把 F 同时写作目标名称，目标无法核对。一次调用 329 tokens 后停止。
* 10，g-048ac066b7。深色、暖纸与浅色截图主色不同，主题按钮在 Chromium 完整无障碍树仅有焦点变化，没有已选、按下或相关说明，未测试真人语音。选中主题文字后，设计落在标题 L01 和搜索键盘逻辑 L08，未定位到主题选项本身。首次工程回执在本地 TypeScript 5.9.3 实际重算出 7 个语法错误，首个为第 206 行 TS1005。第二次回执 L01 内容与原文相同，L08 同时要求替换和追加，未构成有效提案。四次调用 2774 tokens。详见 parse.log 与 stop.log。

三题均在送审前技术停止，合计 7 次调用计 4100 tokens，全部已结算，无待处理项。无试验补丁、施工、独审请求、独审签署、交付或签收。没有可独立构建和测试的正式候选。9、10 的签署进程问题未造成三次技术停止。未知题端到端通过 0/3。

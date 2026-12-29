# 第三项首次盲测未通过

冻结原话「我在手机上写想法，有时想推倒重来。能让我一按就清空正在写的内容，留在这里接着写吗？别把没写好的发出去。」

- wish.txt 为无末尾换行的 UTF-8 原话，SHA-256 为 74abc3d4abd0965395ea937a5145e8f8af441e97f6cd5d9c10fc20eff5cc714a
- check.py 的 SHA-256 为 33b4bd073ba4dbe364ebe6d7f4acc5a42441137c8bbe94c3364fdd3072ff4b87
- 首次试验后向施工者披露。后续仅可用作公开回归题。

## 原版

在 390 与 1366 宽 Chromium 上输入多行草稿。要求能用一个清晰动作清空并停留原处，空内容不能提交，可以重写，直至明确点「仅讨论」才保存新内容。原版只有取消、仅讨论、交给绽等按钮，没有对应操作。脚本定位不到同义名称时需人工查看实际界面。两次失败日志保留在 original-*.log。采用 3cecc53 解压包，其 backend、src、scripts 和 docs/batch3/round12-kit 与 e2aab1b 无差异。390 为触摸模拟。

在具备 Chromium、Playwright 的本机，KIT 指向已解压的 zhan-local，FIX 指向 e2aab1b 的 scripts 目录。测试在独立目录创建临时资料，不复用用户工作区。

```sh
D=docs/batch3/round22-audit
PYTHONPATH="$FIX" python3 -Bu "$D/blind3/check.py" "$KIT" 390
PYTHONPATH="$FIX" python3 -Bu "$D/blind3/check.py" "$KIT" 1366
```

## 发行包与实单

版本 8a4ba96a8a977a4ca143070a885f42ac4e7cc60b，Linux ZIP SHA-256 为 dad8be75e82c74414858241fa436405f1aea5e6d8d77a5186c3c42917c06b5bc。全新 --develop 工作区，已核定的本机引擎，七席，独审公钥，12 次调用上限，32 份授权原件与 e2aab1b 相同。使用发行包的 samples、organization 布局。提交前已分别通报原话和脚本摘要。一次 Chromium 390 宽手动连接流程，经「说说我的想法」原字节填写，只点一次「交给绽」，仅一次目标提交，200 后关页。原话摘要与目标 g-8372325269 的授权记录相同。重开详情只读，未请求重做、付费、签字或签收。

本人看到「未能生成可核对的修改。原项目没有改变。」详情能准确复述意图，成员记录为个人决策大脑 2 份。原始观察见 submit.log 和 reopen.log，不含连接密钥。两次决策共计 697 token，已完整结算。第二份决策回执的入口选择为「不能确定」。依据原授信、实例、输入、账本及原始回执单独重放，guided_author.py 第 150 行拒绝未选定的入口。未形成候选、预检请求、工程写入或交付，无法签发退回、通过或执行返工。没有候选可编译或按新界面复测。官方启动日志留在本机。

## 只读复算

KIT 指向本次 8a4ba96 解压包，GOAL 指向该实例 work/goals/g-8372325269，PUBLIC 指向独立公钥身份。依赖同一已授权现场及含 e2aab1b 的本机仓库，不启动模型。

```sh
PYTHONPATH="$D:$KIT/backend" python3 -B "$D/blind3/stopped.py" "$GOAL/mandate.json" "$PUBLIC"
```

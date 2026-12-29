# 已公布的第 21 至 23 题如何复测

本次复测始于原题公开之后。保持[封存时原文和材料摘要](../round22/frozen/field21-23-precommit.log)及 87f4447 的 36 份源码不变。先逐个核对原文、脚本及失败证据，再使用原始 Chromium 程序、单独新建的空项目比对原版和候选。只用本地依赖构建，试验服务版本固定在 [service.json](service.json)。

| 题目 | 原始标准 | 计划中的额外观察（本次仅第 22 题有候选） |
|---|---|---|
| 21 | [全局空白提示、一次返回任务](../round22-audit/blind21/criteria.md) | 360 和 320 像素宽下触摸和键盘返回，检查标题和零项状态 |
| 22 | [对话输入框随四行文字撑开并缩小](../round22-audit/blind22/criteria.md) | 360 像素宽，使用 Shift+Enter 和表情，检查焦点、滚动位置、发送入口和替换 |
| 23 | [系统明暗切换、保留暖纸选择](../round22-audit/blind23/criteria.md) | 读取任务卡和任务背景两处明暗，手选深色后切换系统偏好 |

复测使用本机 Chromium 的桌面或移动设备仿真。额外观察采用另一空项目，另行记录异常请求与页面错误。只在正式候选出现后运行候选测试。遇到准备故障先检查环境和原件，不将测试工具故障列作产品失败。停止在提案阶段的实例只核对已有回执、授权、任期和费用，不对不存在的候选签名。

在本目录和原机器上，从尚无 independent38 的临时空间开始。构建时将原有模块各自链接到工作副本，打包时仅暂存包元数据、许可证与 TypeScript 运行文件。以下命令重新生成本目录里的基线记录，应在单独检出的副本上运行。

```bash
set -eu
D="$PWD"
T=/opt/zhan-history/site-09/independent38
bash init.sh >baseline/build.log 2>&1
(cd "$T/base" && bash "$D/pack.sh" "$T/original.zip") >baseline/package.log
mv "$T/base/package-deps" "$T/baseline-deps"
(cd "$T" && unzip -q original.zip)
python -B package.py >service.log
python -B baseline.py >baseline/check.log
```

原现场中的步骤按实际状态选取。bind.py 比对请求摘要、一次 POST 和对应公钥。verify.py 在第 22 轮只读复核代码上适配公开题、V36 和 trial.v2，用提供的回执离线重建提案。stop.py 复核停止状态。run.py 在新副本应用补丁，核对构建、打包、原题和额外测试、反向恢复和再次应用。report.py 调用冻结服务的 preflight。review.py 比对已写入文件、历史、授权、合同和交付请求精确字节。finish.py 复核结算与签名状态。offline.py、roundtrip.py 用投递方下载的归档独立比对离线包与正反向补丁。上述脚本不签署或签收。

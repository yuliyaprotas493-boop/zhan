# 复核范围与依据

题目按[首试冻结记录](../round22/frozen/field21-23-precommit.log)核对原文、检查程序、原版截图及说明，以题目公布前保存的[第 21 题](../round22-audit/blind21/criteria.md)和[第 23 题](../round22-audit/blind23/criteria.md)行为标准裁定。两题均已公布，只能用于公开复考。

## 构建对照

以下命令需要原机的本地依赖及冻结试用包。建议在独立检出目录中执行，临时目录 independent40 必须尚未建立。脚本在工作副本内按模块链接本地依赖，只在打包时暂存必要的许可、元数据和 TypeScript 编译器。

```bash
set -eu
D="$PWD"
S=/opt/zhan-history/site-09
T=$S/independent40
bash init.sh >baseline/build.log 2>&1
(cd "$T/base" && bash "$D/pack.sh" "$T/original.zip" "$S/zhan-v9-fb60e4e/zhan-local") >baseline/package.log
mv "$T/base/package-deps" "$T/baseline-deps"
(cd "$T" && unzip -q original.zip)
python -B package.py theme40 >theme40-service.log
python -B baseline.py >baseline/check.log
```

## 实单审查

以下程序只适用于当时的现场、对应的冻结版本及材料。复查归档用 `python -IB records.py` 即可。各阶段程序均不包含签名能力，也不会代用户签收。

1. bind.py 对比单次网页投递的愿望摘要、响应、目标与公开审查身份。package.py 逐件核对冻结包、授权源文件、脚本和程序。verify.py 复用[第 22 轮审查代码](../round22-audit/proposal_audit.py)，适配指定身份、版本、公开题和 trial.v2。只读重放实际回执，核对七席、任期、授权、身份分离、调用、履历、结算和每一份原件，无模型推理。
2. run.py 对空白副本应用候选原补丁、比对预期文件，进行类型检查和打包，分别用原题和 extra.py 在本机新项目上实测。反向应用须恢复原版全部 36 份文件，正向重放须与实测一致。report.py 生成记录并交由冻结服务包的 preflight 检验。审查人依据实际行为决定是否签署，预检本身不会批准。
3. review.py 在每次待审时，重建所有相关执行记录、合同、输入输出、审批原文，核对交付文件与试验输出。多文件时须核实已签署的先决项，复算清单内容，复审时比对各文件两次记录仅有参与履历一项发生变化。index 是汇总单元，不算额外修改的源码。
4. finish.py 在服务已标记完成后重新核验授权、账本、签名、履历、文件和未签收状态。offline.py 在临时空间独立组装证明并验签。roundtrip.py 分别用两个宽度下载的原补丁在独立副本中重放修改和还原。

## 第 23 题额外对照

在全新项目里切换系统明暗，手选深色，再切换系统。用“重置布局”恢复跟随，然后在系统本来就是深色时点一次深色，确认即使选中同色也会锁定。用任务卡及背景上两个固定点读取亮度。

旧设置单独验证。先在 87f4447 上读取默认写入的布局记录，依次手选深色、暖纸、浅色，保存每次实际写入的偏好值。将对应字节装入候选的三个独立浏览器上下文，各在相反明暗下启动，再切换系统，检查偏好值、实际主题和两个位置的 RGB。只复制布局偏好一个字段，未原地更新现有用户的浏览器。

## 第 21 题额外对照

V39 使用同一份独立原版，三个程序与 V38 同摘要。执行 `python -B package.py blank40` 核对服务。blank.py 先调用 extra.py 在 360 和 320 像素宽度下分别触摸返回和键盘返回。再单独启动原版与候选空项目，核对成果、裁决及任务页的标题、正文和按钮。

非空检查独立于浏览器与真实服务。用相同的本机 TypeScript 和 React 在 Node 中分别加载原版和候选 SpaceViews.tsx，传入一项或两项合成数据，分别折叠和展开各项。在全局与成果两个视图比较静态 HTML 原文及每条标题、摘要是否显示。未向任何原项目写入这些数据。

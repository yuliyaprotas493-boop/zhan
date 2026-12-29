# 历史阻断项复跑记录

独立工作树固定在 `8fce3896bd6c5e32587f815b790a97503f135179`。先检查工作树干净及三份 release 的真实路径，再按下列顺序在本地运行。入口及其嵌套的七份 `regression.sh` 与提交 `e2aab1b` 逐份比对无差异。旧脚本调用的是本次基线里的产品及测试模块。

## 首次运行

Vite 构建、TypeScript 检查、第 20 轮完整入口的退出码依次为 0、0、0。没有重跑、跳过或中止。11 组 Python 单元测试按输出顺序分别为 3、16、32、22、6、9、5、59、10、116、19，共 **297 项通过**。按完整用例名与第 20 轮 [原记录](../../round20/evidence/regression.log) 比对，原 296 项全部在内。多出的一项为 `stage_e.test_project_events.Events.test_private_edits_and_revocation_only_emit_refresh_hints`，检查编辑和撤权事件只携带刷新提示。

[完整脱敏日志](regression.log) 保留测试名称、各组原始计数、耗时、构建摘要和浏览器检查。去掉终端控制符、临时路径及样例目标的动态标识和明细。未收录打包产物、演练工作区及截图。

## 范围

- 单元测试只加总各组 `Ran … tests`。结构检查、Node 验证、编辑器交叉比对、浏览器操作、历史样例和计时原始记录复算另计，不拆作单元测试，也没有重做历史签署。
- 原样执行第 20 轮入口及其递归调用。第 13 轮 Chromium 在 390、320、1366 宽度分别完成 11 次编辑和 1 个授权目标，均一次通过。独立解包的默认空态、仅讨论、清单和查重待审、重开保留两单及 6 份回执均通过。未连接模型或使用付费接口。
- 本次只覆盖脚本列出的检查。没有执行全库测试发现、新版研发模型推理、独审放行、用户签收、最新 ZIP 下载真机流程或性能复测。第 13 和 14 轮规模数据直接复算历史记录。

## 复现

需已有本机依赖和当前树的三份 Rust release。Python 3.12.14，Node 24.22.3，npm 11.19.1，TypeScript 5.9.3，rolldown-vite 7.3.1，Chromium 156.0.8078.79。

```sh
set -eu
umask 077
private=$(mktemp -d)
export PYTHONPATH="$PWD/backend" PYTHONDONTWRITEBYTECODE=1
export CONSOLE_CORE_BIN="$PWD/backend/core-rust/target/release/console-core"
export CHROMIUM_PATH=/usr/bin/chromium GENAI_SPANS_DB="$private/spans.db"
export STAGE_E_MODEL_ALLOW_PAID=0 STAGE_E_MODEL_ROUTE_FILE=''
export npm_config_offline=true npm_config_audit=false npm_config_fund=false CARGO_NET_OFFLINE=true
npx vite build --config vite.stage-e-genui.config.ts
npx tsc --noEmit
bash docs/batch3/round20/regression.sh "$private/results"
```

实际运行的本地程序 SHA-256 已按文件核对，均解析到本工作树内。

```text
54f0e6c1eee0344b4c30b917d02c58331bfd2913a64ddfa54f65103030e61b14  backend/runtime-rust/target/release/gen-runtime
08550268cb3af154f1b84e8a6477167cca2e048c4fcf3acdb1cd5dd61e061bfd  backend/core-rust/target/release/console-core
2a8fc9ec38ca586bad282b2b6bf328eaad64056eab24f02f9b3314bcdc2564b9  backend/genkernel-rust/target/release/genkernel
```

# V9 任务详情中的拒绝与待核对记录

复算版本 `5bf0d43583e4602860312a6a74ab022b2d91dcd7`。与[上次记录](../README.md)相比，标准输出丢失、旧版未知记录重开两项的详情回执数从 1 变为 0。两项预算均仍由账本持有，执行步数未知，页面显示“待处理 1”“费用未知，不按零元计”，并提醒先核对原来的执行记录，本单不会自动重做。

| 演练条件 | 最后委派事件 | B 执行步 | C 成员回执 | 运行时文件 / 交接胶囊调用 / V9 回执 | 展开后的截图 |
|---|---|---|---|---|---|
| `--max-processes 0` | failed | 结算 0 | 0 | 0 / 0 / 0 | [320](screens/process_limit-320.png) · [1280](screens/process_limit-1280.png) |
| `--max-concurrent 0` | failed | 结算 0 | 0 | 0 / 0 / 0 | [320](screens/concurrency_limit-320.png) · [1280](screens/concurrency_limit-1280.png) |
| 一项完成、一项受拒 | awaiting_review、failed | 结算 1、0 | 1、0 | 1 / 1 / 1 | [320](screens/mixed-320.png) · [1280](screens/mixed-1280.png) |
| 拒绝原始输出丢失 | unknown | 持有 | 0 | 0 / 0 / 0 | [320](screens/lost-320.png) · [1280](screens/lost-1280.png) |
| 旧版未知记录重开 | unknown | 持有 | 0 | 0 / 0 / 0 | [320](screens/upgrade-320.png) · [1280](screens/upgrade-1280.png) |

三项明确拒绝均显示“本机资源不足，已停止”，受拒的步骤没有 started、executed 事件。纯拒绝显示“本机施工未开工，执行用量 0 步”。混合单保留“已核对材料 1/2 份”和完成项的回执。五项恢复、扫描和原请求再次提交后的新增派发次数均为 0，没有交付或用户签收。完整事件、页面文字与宽度见 [results.json](results.json)，SHA-256 为 `8c45ab3dde3ccb8523cdc5c069de7bb0a2e04a6ebbbd5681fab5aaf6292acdb9`。

## 复算范围和命令

复用[首次复测脚本](../recheck.py)和同一 Rust 运行时。每次使用全新临时数据，旧版记录通过本地 `cab18fd` 生成。另将重开后的实际视图直接交给 V9 组件，在离线 Chromium 156.0.8078.79 内双击任务卡并展开执行记录。320 × 844 与 1280 × 844 视口下详情宽度为 320 与 430 像素，十次最大横向溢出均为 0。此项覆盖本机组件渲染与交互，未验证网络传输、真实手机、模型或签审。

按上次复算条件另需本机 Vite、Python Playwright 和 `/usr/bin/chromium`。在仓库根目录运行，实测用本机子进程监督器包装 Python 命令，以下四组测试共 22 项通过。最后一条命令可附加 `--images 新目录名` 写出截图，默认仅输出 JSON。

```sh
cargo build --release --locked --offline --manifest-path backend/runtime-rust/Cargo.toml
PYTHONPATH="$PWD/backend" python3 -B -m unittest stage_e.test_admission_evidence stage_e.test_resource_refusal stage_e.test_project_restart stage_e.test_order_progress
python3 -IB docs/batch3/round22-refusal-recheck/5bf0d43/layout.py
```

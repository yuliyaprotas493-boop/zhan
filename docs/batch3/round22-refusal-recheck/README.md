# 本机拒绝与未知结果复测

复测基线 `4f4581c16a3ae4cbf83b18645307696e680bb78c`。原反例 `33e8cbd` 的测试文件与此版本相同。两个测试模块的 13 项均通过，其中包括拒绝证明缺失、写入中断、归还成员控制权失败和剩余额度。

**仍有一处数字不一致。** 标准输出丢失及旧版未知记录重开时，任务详情显示“回执 1”。这两个场景均未收到可证实执行的回执，运行时回执文件、成员回执与交接胶囊调用均为 0。页面同时明确提示费用未知、步骤需核对，账本仍保留预算，没有重派。此版本的 `views.py`、`request_identity.py` 排除了明确拒绝的记录，仍统计了无调用标识的未知占位记录。

| 临时演练 | 最后委派事件 | B 执行步 | C 成员回执 | V9 详情回执 | 重派 |
|---|---|---:|---:|---:|---:|
| 显式进程上限 0 | failed | 0 | 0 | 0 | 0 |
| 显式并发上限 0 | failed | 0 | 0 | 0 | 0 |
| 一项完成、一项受拒 | awaiting_review、failed | 1、0 | 1、0 | 1 | 0 |
| 标准输出丢失 | unknown | 待核对 | 0 | 1 | 0 |
| 旧版未知结果迁入 | unknown | 待核对 | 0 | 1 | 0 |

拒绝事件前没有 started 或 executed。纯拒绝的详情显示“本机施工未开工，执行用量 0 步”。混合情况只保留已执行的一步。全部场景均未交付、未签收。完整可见文字与事件序列见 [results.json](results.json)。

## 本地复算

在当前分支根目录运行。需要 Linux、本地 Rust 工具链、现有内核及组织组件、已安装的 Node.js、TypeScript 和 React。混合用例使用两名可并行的成员。复算依赖本地 Git 对象 `cab18fd`，不下载文件。

```sh
cargo build --release --locked --offline --manifest-path backend/runtime-rust/Cargo.toml
PYTHONPATH="$PWD/backend" python3 -B -m unittest stage_e.test_resource_refusal stage_e.test_admission_evidence
python3 -IB docs/batch3/round22-refusal-recheck/recheck.py
```

运行时二进制 SHA-256 为 `f9721604f195518e8b17805315deaf3748e0aaded576ab72084f4915c6f0f7bb`。复测时由本机子进程监督器回收进程。五个场景各用新临时目录，直接调用本地 Rust CLI。旧记录由单独 Python 进程加载 `cab18fd` 的相关生产模块，沿用同一个运行时与测试夹具生成。重开后执行恢复、队列扫描、原请求再提交和再次扫描，检查已派次数及预算状态。

详情取自实际项目数据，经 V9 适配器和 React 的 DetailSheet 静态渲染得到，包含可展开的执行记录文字。未启动浏览器或网络服务，未验证视觉布局。未运行模型或代行审查。

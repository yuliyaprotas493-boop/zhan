# 私用离线包构建和复验

在同一受信仓库版本中构建。准备好 Linux x86_64 本地的三个 release 程序、包含标准库版权文档的对应 Rust 工具链、从受信锁文件安装的网页依赖和本地 Vite 产物。试用端无需这些构建工具。在没有其他进程更新构建输入时运行。输出路径不能已存在。

```sh
for crate in core-rust genkernel-rust runtime-rust
do
  cargo build --offline --release --manifest-path "backend/$crate/Cargo.toml"
done
./node_modules/.bin/vite build --config vite.stage-e-genui.config.ts
python3 scripts/zhan_local_kit.py --root "$PWD" --output "$HOME/zhan-local.zip"
python3 scripts/test_zhan_local_kit.py --root "$PWD" --python "$(command -v python3)"
```

打包脚本取 `--root` 的 HEAD 白名单文件和脚本所在仓库 HEAD 的启动器、试用说明。名册模板只取公开名称和职责。三个程序由本项目 Rust 源码及内部 stage-e-json 构建，运行依赖为宿主 glibc 和 libgcc_s。取标准库文档中的版权及 MIT 文本。校验 package-lock 与本地 React、React DOM、Scheduler、Vite、Rolldown 版本和 MIT 许可，将声明放入压缩包。只收录入口引用的 JS、CSS 和与源模板匹配的 HTML。自检中 console-core 的固定令牌样例来自 `backend/core-rust/src/selftest.rs` 和 `selftest2.rs`。

只读已构建的程序和前端，要求由本人从相应版本可靠构建。文件格式和常见凭据筛查无法证明任意外部产物的来源。启动器与清单属于同一信任边界。解压前另核对可信 ZIP 摘要。固定文件顺序、时间、模式和压缩级别，同版本、相同产物和相同工具环境内连续打包比对摘要。不同版本和工具链不承诺相同摘要。

构建端复验需要 Python Playwright、本机 Chromium、cryptography。用临时 HOME 和解压目录，以精简环境启动服务，禁止网页请求其他地址。首启禁用 site-packages，验证默认空态与仅讨论未派工，另在独立目录提交两个授权目标，停机后用独审助手复算，再次启动核对原有回执。额外检查意外审查字段、样例和静态文件的拒绝。研发模式仅检查离线模块导入、嵌套源码读取、格式限制及未授权启动拒绝，不提供模型、引擎或推理实测。没有线上模型、外部审批、真实用户签收、生产数据及公开发行。所有者可在包内 README 查看启动和独审方式。

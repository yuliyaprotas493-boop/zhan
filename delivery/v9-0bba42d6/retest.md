# 绽 V9 组织、蜂群和对话的现场记录

运行代码和安装包来自 0bba42d6ce0a18ebf41da1d11f28815da27478b3，前一版空首页来自 c8b47480d8f2a3f9c87c57a089e566c29fa81d55。
同一安装包的 SHA-256 为 db176177b5de9a8da9182f224a78094efb94c6d8750a6f1bb3459cbe4735b4ac。浏览器为 Linux Chromium 156.0.8078.79，由 Playwright 自动操作临时主人空间。桌面 1280，移动为 390 和 320 触摸视口，尚未用实体手机。
主结果按案例汇总。共 19 个场景，35 次独立启动的浏览器会话，173 张本版截图。浏览器使用安装包的实际本机服务和测试文件。人为中断请求与撤权均标在测试中。没有向页面注入模型回复、独审结论或用户签字。
测试身份签收与真实用户签收分开记录。对话和工程不是同一权限。liveDispatch 保持 false，未在生产数据、外部厂商、付费账本或远端设备上运行。

## 使用方法

- 在此目录用 sha256sum -c SHA256SUMS 校验各文件。打开 summary.json 核对运行版、安装包和视频摘要。
- cases 下有各场景的原始 JSON 和截图。其中 start 为两次启动。conversation 和 learning 在独立临时环境生成测试文件，下载试用副本和独审材料，在测试进程内审计后临时环境被回收，不保留私钥、个人工作区或会话链接。
- journey 和 feedback 在隔离环境使用已核验的本地 Qwen3-4B-Q4_K_M，每个空间一次只运行一项推理。前者在 UI 选择 4 个推理线程并授权 6 次。后者只用 1 个推理线程，授权 4 次，收到 2 条后再问并中途停止，保留 1 项未知占用，释放 1 项未启动的排队占用。其余 14 个组织场景全程 0 模型用量。
- recordings 中的 timing.json 只描述首次打开时录制的画面顺序和时间点。另附 MP4 和离线图册，按原顺序采样，缩短等待、停留重点画面、无声。速度请看 result.json 的实际耗时。两轮及不同线程配置不能当作性能对比。
- logs 含测试名、结果及脱敏构建日志。Vite 对单个 JS 文件超过 500 kB 仍有提示。后端测试对应 d22f93205eac740880f08b287934aabbb2ebbc01，使用前核对 backend 目录与运行版一致。
- desktop 下另有一次 1280 像素桌面操作的独立原始记录、分步截图及视频时间表。它不计入 19 个场景。
- controls 下的旧版和复算独立于当前结果。66ec6150 真实浏览器的三条回件在本版直接复算。before 记录旧提示曾指向 Muse，核对的实际对象是太子。controls 只供诊断，不计入当前通过数。
- legacy.md 保留旧仓 16 类视图、23 个专题、6 个页签、53 条功能记录的对应位置及缺口。四组存在重叠。

## 在源码根目录复测

需要本版测试依赖、/usr/bin/chromium、隔离临时目录、Python Playwright、能运行随包程序的 Linux 环境。请将 APP 设为解压后 start.py 的绝对路径，ENGINE 设为已核验的本机引擎目录。每次输出均使用未存在的空目录名。运行脚本时保留 Python 断言。

```bash
set -e
OUT=$(mktemp -d)
export PYTHONPATH=$PWD/backend
python3 -B -m unittest -v stage_e.test_dialogue stage_e.test_dialogue_inference stage_e.test_personal_space stage_e.test_dialogue_templates stage_e.test_dialogue_activity stage_e.test_dialogue_totals stage_e.test_inference_stop_reasons stage_e.test_workspace_switch stage_e.test_project_shelf stage_e.test_dialogue_device stage_e.test_fixed_roster stage_e.test_constitution stage_e.test_member_activity stage_e.test_member_binding stage_e.test_member_handoff_activity stage_e.test_development_member stage_e.test_personal_projection stage_e.test_roster_lifecycle stage_e.test_discussion_visibility stage_e.test_discussion_journal stage_e.test_discussion_reply stage_e.test_discussion_exploration stage_e.test_cost_discussion
for test in src/stage-e-genui/v9/test*.ts
do
  node "$test"
done
python3 -IBu scripts/test_zhan_personal_start.py --app "$APP" --output "$OUT/start"
for case in conversation learning
do
  python3 -Bu scripts/test_zhan_text_lifecycle.py --case "$case" --app "$APP" --output "$OUT/$case"
done
for name in receipts:390 branches:390 navigation:390 todos:320 offline:390 teamwork:320 board:390 contacts:390 quoting:390 departments:390 files:320 manage:390 pending:390 writing:390
do
  python3 -IBu scripts/test_zhan_organization_browser.py --case "${name%:*}" --width "${name#*:}" --app "$APP" --output "$OUT/${name%:*}"
done
python3 -IBu scripts/test_zhan_organization_browser.py --case feedback --width 390 --engine "$ENGINE" --app "$APP" --output "$OUT/feedback"
python3 -IBu scripts/test_zhan_organization_browser.py --case journey --width 390 --threads 4 --engine "$ENGINE" --app "$APP" --output "$OUT/journey"
```

脚本直接运行会留原始记录和截图，本次在两个模型场景额外捕获 Chromium 截屏流。模型文本和耗时会随机器、推理线程和资源负载变化。

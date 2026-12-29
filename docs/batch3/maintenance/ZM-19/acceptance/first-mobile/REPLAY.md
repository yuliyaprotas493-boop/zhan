# 复核与复跑

## 只读核对

在本目录运行以下命令。仅需要 Python 3.11 及标准库，绝不读取安装目录、试件和私有数据。

```bash
sha256sum --quiet --check SHA256SUMS
python3 -IB verify.py
```

`verify.py` 重新计算冻结约定、用例原件与预期改动、脚本快照、每次运行记录及全部截图的摘要。它还核对 PNG 长宽和分块校验、安装版本、两位测试身份不同、动作计数、先等候后提交、收件前零操作、两次领件返回同一试件、各入口所见状态、复查仍为同一原单、进程正常退出以及所有文件的清单。记录中的 `ms` 是各组从启动验收脚本准备临时环境开始的单调计时，进程的开始和结束值按测试端调用及取得返回时计。它们不等于送达落盘的准确时间。离线复核能核对留档的一致性，不能重做已销毁的临时签署或代替实机复测。

## 本机独立复跑

将本目录复制到一个新的空工作目录下，保留目录名 `public`。需要 Linux、可使用的 CPU 4、Python 3.11 或兼容版本、Playwright Python 库、`/usr/bin/chromium`、中文字体、`taskset`、`nice` 以及调用方的本地子进程回收脚本。回收脚本应接受完整命令参数，负责回收所有后代进程并返回主命令状态。请预先提供与 `candidate.json` 相符的发行 ZIP，不启动其他服务，无须下载任何内容。

在空工作目录中将 `ZIP`、`CHILDWATCH` 设为以上两份本机文件的绝对路径，逐一执行。用未用过的组名，保留任何先前中断记录。每次解压后独立启动两次应用。默认每组收件等待上限 600 秒。保留充足时间完成中文浏览器启动和冷重开。

```bash
set -eu
digest=$(python3 -IB -c "import json; print(json.load(open('public/candidate.json'))['archiveSha256'])")
revision=$(python3 -IB -c "import json; print(json.load(open('public/candidate.json'))['revision'])")
bash public/run.sh "$CHILDWATCH" --zip "$ZIP" --sha256 "$digest" --revision "$revision" --width 390 --run repeat-phone
bash public/run.sh "$CHILDWATCH" --zip "$ZIP" --sha256 "$digest" --revision "$revision" --width 1280 --run repeat-desk
```

启动脚本 `run.sh` 限制一个 CPU 和 nice 12，调用 `scripts/receive.py`，只在复制的工作目录内生成一次性环境与新的验收组。每组结束清除临时身份和独立安装。每次运行的精确脚本副本在 `scripts/run-<摘要前十四位>.py`，`runs/<组名>/result.json` 记录全长摘要。整理新增结果时，仅在复跑副本的 `public` 内执行以下命令。生成的清单是复跑副本的新清单，请保留发布的原始清单用于对照。

```bash
cd public
python3 -IB verify.py --index
sha256sum --quiet --check SHA256SUMS
python3 -IB verify.py
```

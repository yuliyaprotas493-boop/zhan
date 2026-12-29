# ZM-19 终端独立对照

只使用 b29ae860 的旧包和相同提交的公开安装测试辅助程序。与上一单公开的晨间报表原话、两份文件和改动一致。经正式工程启动入口和 V9 发出一张命令行普通工程工单，工单上限 4。作者和独审员各用本次新建的一份临时身份，两个服务会话的集成状态都是 liveDispatch=false。未执行试件、调用模型、审阅裁决或签收。

- 作者未交回时，用独立原件指定目标目录运行 inspect，退出码 1，无副本。
- 同一单实际领单、修改并交回。试件已生成后，6.112 秒内检查 30 次，指定的目标目录没有自行出现。这只观察了未运行领件命令的这一段时间和这一个目录。
- 手动 inspect 成功。两份文件的摘要与作者交回一致，只有标题源码变化，英文说明与两套独立原件一致。领件前后和同包重启三次 orders 均为“等待独审 · 第 1 轮”。同一张原单、同一份试件的落盘摘要未变。这里实测的是终端状态，个人原话另行核验。

## 离线复算

在此目录使用 Python 3.11 或更高版本，只需标准库。

```sh
sha256sum -c SHA256SUMS
python3 -B verify_baseline.py
```

复算以当时记录的状态、时间、命令退出值、两份文件的明文和现场逐文件摘要为准。未保留任何身份目录、工程目录、一次性地址或签字材料，故不能在离线复算中重新验签。BASELINE.sha256 为形成结果时的首份清单，SHA256SUMS 另含此说明及离线脚本。

## 再跑一次正式安装包

在受信 Linux x86_64 环境准备指定 ZIP、Python 3.11 以上、cryptography、Playwright、/usr/bin/chromium 和上级指定的本机 childwatch.py。使用较短的新私有测试路径，将 baseline.py、fixture.py、run.sh 复制到那里，进入该测试路径，设置 REPO 指向已包含旧提交的版本库，ZIP 指向旧包。run.sh 中的 childwatch.py 为本次使用的宿主路径，在其他机器用等效绝对路径替换。每次重跑重新生成临时身份与工单，不能要求动态摘要和时长相同。

```sh
set -eu
umask 077
mkdir private
git -C "$REPO" show b29ae860a77c7e9936c0b17bdc768b2795a60a25:scripts/test_zhan_project_kit.py > private/test_zhan_project_kit.py
echo 'fbec52c4bf358eef02783eb3bd09728a1756e4976fcd03a0fb8e46861630216a  private/test_zhan_project_kit.py' | sha256sum -c -
echo "7c6d53cea6da447fd1b4e150c97ecd4ae86995fe1cf67676ec7a04744fd5d660  $ZIP" | sha256sum -c -
unzip -q "$ZIP"
bash run.sh baseline.py zhan-project/start.py "$ZIP" repeat.json
```

辅助脚本只调用 serve、connected、submit、wait_for 四个公开函数。不可运行其余签审或签收测试。首次冻结条件见 freeze.md，候选结果不写入本目录。

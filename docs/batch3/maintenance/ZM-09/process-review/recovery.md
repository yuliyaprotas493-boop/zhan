# ZM-09 续修工程已登记、新页未连接时中断

**原目录冷启动后能从「工程项目」找回唯一的续修版，无需再次授权新建。** e3d4bec0 安装包、Chromium 和 [53332926 的脚本](../../../../../scripts/test_zhan_version_recovery_qa.py)首轮运行退出 0。[原始记录](recovery-e3d4bec0.json)列出三个下载包、离线验签还原、前后工单、工程来源和额度。此项补测覆盖首次权限核验中未测的真实界面按钮和一个明确的中断时点。

1. 在全新临时 HOME 用冻结的公开材料创建两张额度的原工程。首单 g-1a8d7a0385 的完整试用包只匹配 first，核验独审、原话、原件和离线还原后，仅对本轮的隔离测试首单签收一次。
2. 从已签收的详情打开续修，核对来源、额度、两个岗位和首版完整文件。在界面点「授权并打开续修版」。创建请求已返回 200，续修工程已有 started 登记。Chromium 将目标页首个导航请求留在发送前，目标页未连接，未兑换启动链接。
3. 仅对脚本直接创建的该临时桌面进程句柄执行 SIGKILL，确认退出码为 -9。关闭页面窗口，保留原目录另启同一安装包。通过个人空间「工程项目」实际检查两份授权并打开续修工程。第二个应用正常退出。
4. 目录和个人工程列表均只有原工程及一个续修工程。原工程上限 2、余 1，原派工、试用、独审决定、核验报告和签收记录摘要未变。续修工程上限 1、余 1，工作原件和独立对照都与首版完整副本逐字节一致。重启前后零工单、零退回、零复用、无第二次签收。未对真实用户交付作决定。

只覆盖本机已经登记、切换成功回应送达、新页面尚未连接时的进程终止。未模拟登记写入途中断电、磁盘损坏或跨设备恢复。

## 复跑

在仓库根目录执行。输出必须是未使用的文件名。每轮都会在全新临时账户完成一次受前置核验约束的样本签收，结束时删除临时目录。

```sh
source /workspace/scratch/envz
export PYTHONPATH="$PWD/backend"
APP=/opt/zhan-history/site-10/zhan-project-e3d4bec0/zhan-project/start.py
D=docs/batch3/maintenance/ZM-09/process-review
nice -n 8 python -B /opt/zhan-history/site-09/childwatch.py python -B \
  scripts/test_zhan_version_recovery_qa.py "$APP" "$D/recovery-repeat.json"
```

# ZM-10 最终候选服务端授权与并发复测

**通过。** [a93db02d 实包记录](authority-a93db02d.json)与[第一次通过的记录](authority-a0a81abd-2.json)对照，17 个拒绝场景及其 HTTP 状态、两次确认的结果、确认前和恢复后的台账均一致。每次使用全新的临时 HOME。原脚本 cacc14ee 未更改。安装包 SHA-256、解压条目和运行版本均已核对，两次应用运行和测试自身都退出 0。

- 同文不同来源、无效或无命中的原话、不可用的想法、旧预览、工程撤权及普通工程都未获得交办权限。确认前 0 单，剩余 1 张。
- 两个已连接的本机客户端并发确认，分别返回 200 和 409。测试未读取成功响应体，未兑换切换地址。重启后只有原想法显示已指派，额度余 0。
- 从原想法回到 g-c2c6e45b10，原话与原件一致。两个工程总计 1 单，0 退回，0 复用，未签收。

这轮只复测服务端行为，不据此判断界面暂停和恢复提示。任期与桌面同时更新等限制仍见[原判据](README.md)。

```sh
source /workspace/scratch/envz
export PYTHONPATH="$PWD/backend"
D=docs/batch3/maintenance/ZM-10/process-review
APP=/opt/zhan-history/site-10/zhan-project-a93db02d/zhan-project/start.py
nice -n 11 python -B /opt/zhan-history/site-09/childwatch.py python -B \
  scripts/test_zhan_commission_authority_qa.py "$APP" a93db02de509efef1f297970e760b8a36f8d0338 \
  cd79a10636597f2d4ba8376c2f3964c0663c296af8e2a12cfddc3a6f39c60059 "$D/repeat-a93db02d.json"
```

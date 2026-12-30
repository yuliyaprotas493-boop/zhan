# 用本机持久队列接收一份已签名请求

维护者可在 Linux 源码目录独立运行。生成或取得副本前，先确认仓库、原始事件在本机暂存和标题留存的授权。这里只处理 GitHub 新工单。不会启动规划器、向仓库回写、联系 Cloudflare 或替你部署服务。

## 验证

使用 Node 24、Python 3.12 与已核对来源的本地开发依赖。依赖只用于本机收件入口，不随 V9 分发。官方 npm 包 miniflare 5.20261217.1 是 MIT 许可，依赖 workerd 1.20261217.1 是 Apache-2.0 许可。以独立目录安装，不改项目依赖。下面第一条需要访问 npm 官方源。已有依赖时跳过。

```sh
npm install --prefix /个人目录/运行时 --no-audit --no-fund --ignore-scripts --save-exact miniflare@5.20261217.1
export NODE_PATH=/个人目录/运行时/node_modules
python3 -IB scripts/test_local_issue_intake.py --workerd -v
```

该测试使用随机密钥和合成事件，运行原 Worker 和 Miniflare 的原生 Queue 绑定与消费器。先拒绝错误签名，再在收件落盘后、本机租约确认前中断一次消费进程，重启重读。另投同一请求一次。应有一条收件、三次投递，其中两次本机确认，一次结果待核。测试不访问真实账号。只测 SQLite 行为时可省略 `--workerd`，这时不运行原生队列。

## 文件

使用本人独占的真实绝对路径。策略、密钥、已签名请求各放在权限 0700 的私有目录内，文件权限 0600，禁止链接。为本机收件库另建空的 0700 目录。下例默认关闭且已过期。仅在获准后填写有效截止时间（Unix 秒）和仓库名称，允许入队才开 `allowQueue`，允许本机消费才开 `allowPull`。标题默认不进入收件摘要。

```json
{
  "schema": "zhan.github-local-policy/v1",
  "repository": "OWNER/REPOSITORY",
  "store": "/个人目录/本机收件",
  "expiresAt": 0,
  "ttlSeconds": 3600,
  "allowQueue": false,
  "allowPull": false,
  "includeTitles": false
}
```

密钥文件只有 `webhookSecret` 一个字段，至少 32 个字符。请求 JSON 只含 `event`、`signature` 和 `raw`，分别保存事件名 issues、原始签名头和原始 UTF-8 请求体字符串。保留换行及空白。不要从浏览器上传这两份文件，不要用真实密钥做演练。

## 单次操作

每步都是单次调用。除第一步外均无须 Node。若操作中断先查审计，保留原库。不要对结果不明的一步盲目重投。

```sh
python3 -IB scripts/local_issue_intake.py --policy /个人目录/policy.json --credentials /个人目录/secret.json --receive /个人目录/request.json
python3 -IB scripts/local_issue_intake.py --policy /个人目录/policy.json --audit
python3 -IB scripts/local_issue_intake.py --policy /个人目录/policy.json --credentials /个人目录/secret.json --pull-once
python3 -IB scripts/zhan_intake_export.py --policy /个人目录/policy.json --output /个人目录/首次收件.json
```

在「外部工单与飞书」只选最后一步的新文件，核对来源、状态和目标话题后保存待办。同一话题按同一工单去重，已处理的待办不会重新添加。该文件无签名，仅供本人核对。安装包也包含最后一步的导出工具。

- Miniflare 本身的 Queue 暂存于内存。原 Worker 的 202 仅表示进入原生队列。消费器把消息交给 Python 在 SQLite 同步落盘，收到提交确认后才确认原生消息。命令成功才表示本机持久队列已入库。进程在此之前中断时需核对审计和原始请求。
- 本机持久队列最多暂存 100 条完整事件及签名，每批最多 5 条。租约 5 秒，过期后手动再次消费。同一消息最多尝试 3 次，再次检查时转入停止重试。每次消费都独立复核签名、仓库、期限和身份冲突。仅在有效收件持久保存后确认匹配租约。已确认和停止重试的条目清除暂存包络，保留审计。离线或授权到期不会自动清理未决暂存。原始请求文件仍由本人保管。
- `--audit` 只读显示本机状态、编号、投递标签、时间和尝试序号，按每页 100 条倒序，可加 `--page 2`。总计 4096 次入队后拒绝再收新件。先核完在途记录，再由所有者决定归档，保留原始收件及去重依据。
- 本机策略和云端策略不能混用。本机导出固定标记 `zhan.github-local-received/v1`。本机租约回执只反映 SQLite 消费状态。实际 GitHub webhook、Cloudflare HTTP Pull、线上 ACK、日志与费用还需另行授权和验证。

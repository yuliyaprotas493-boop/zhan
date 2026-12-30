# 用本机持久队列接收一份已签名请求

本页命令在 Linux 安装包的 `zhan-project` 根目录运行，无须另取源码。源码工作树把命令里的 `tools/` 换成 `scripts/`。请先确认仓库、原始事件在本机暂存和标题留存的授权。这里只处理 GitHub 新工单，不会启动规划器、回写仓库或部署服务。

## 先核对安装

本机工具与云端拉取工具分别提供帮助，查看帮助不会打开外部连接。

```sh
python3 -IB tools/local_issue_intake.py --help
python3 -IB tools/pull_issue_intake.py --help
```

使用带 SQLite 的 Python 3.12。仅本机接收和原生自测还需要 Node 24、官方 Miniflare 5.20261217.1（MIT）及其依赖 workerd 1.20261217.1（Apache-2.0）。安装包包含 Worker 和工具源码，不分发这些运行时。已有相同版本时直接指定所在目录。没有时，以下第一条命令需要访问 npm 官方源，先核准来源、网络及安装目录，只安装到本人独用的目录。

```sh
npm install --prefix /个人目录/运行时 --no-audit --no-fund --ignore-scripts --save-exact miniflare@5.20261217.1
export NODE_PATH=/个人目录/运行时/node_modules
python3 -IB tools/local_issue_intake.py --self-test
```

自测使用临时目录、一次性随机密钥和一条合成的已签名工单，运行原 Worker、Miniflare 原生队列、SQLite 收件、租约确认和导出。没有用户策略、凭据或收件目录参数。自测不会连接 GitHub 和 Cloudflare 云服务，不能证明线上已配置。请勿把合成事件当成真实收件。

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

## 单次本机操作

每步都是单次调用。除第一步外均无须 Node。若操作中断先查审计，保留原库。不要对结果不明的一步盲目重投。

```sh
python3 -IB tools/local_issue_intake.py --policy /个人目录/policy.json --credentials /个人目录/secret.json --receive /个人目录/request.json
python3 -IB tools/local_issue_intake.py --policy /个人目录/policy.json --audit
python3 -IB tools/local_issue_intake.py --policy /个人目录/policy.json --credentials /个人目录/secret.json --pull-once
python3 -IB tools/zhan_intake_export.py --policy /个人目录/policy.json --output /个人目录/首次收件.json
```

在「外部工单与飞书」只选最后一步的新文件，核对来源、状态和目标话题后保存待办。同一话题按同一工单去重，已处理的待办不会重新添加。该文件无签名，仅供本人核对。

- Miniflare 本身的 Queue 暂存于内存。原 Worker 的 202 仅表示进入原生队列。消费器把消息交给 Python 在 SQLite 同步落盘，收到提交确认后才确认原生消息。命令成功才表示本机持久队列已入库。进程在此之前中断时需核对审计和原始请求。
- 本机持久队列最多暂存 100 条完整事件及签名，每批最多 5 条。租约 5 秒，过期后手动再次消费。同一消息最多尝试 3 次，再次检查时转入停止重试。每次消费都独立复核签名、仓库、期限和身份冲突。仅在有效收件持久保存后确认匹配租约。已确认和停止重试的条目清除暂存包络，保留审计。离线或授权到期不会自动清理未决暂存。原始请求文件仍由本人保管。
- `--audit` 只读显示本机状态、编号、投递标签、时间和尝试序号，按每页 100 条倒序，可加 `--page 2`。总计 4096 次入队后拒绝再收新件。先核完在途记录，再由所有者决定归档，保留原始收件及去重依据。
- 本机策略和云端策略不能混用。本机导出固定标记 `zhan.github-local-received/v1`。本机租约回执只反映 SQLite 消费状态。实际 GitHub webhook、Cloudflare HTTP Pull、线上 ACK、日志与费用还需另行授权和验证。

## 云端收件另需授权

参见[维护者说明](README.md)中的真实 Worker、GitHub webhook、专用 HTTP Pull 队列和本机私有策略。源码说明中的 `scripts/pull_issue_intake.py` 对应安装包的 `tools/pull_issue_intake.py`。它与旧版队列共用同一工单标识计算方法，不需要旧规划器。两种策略和收件库分开保存。真实拉取无需 Node，也无需安装 Miniflare。

只有获得仓库和队列管理者明确许可、确认暂存范围与费用，并启用云端策略后，才能运行下面第一条。它会发起一次拉取，成功落盘后确认对应租约，确认会移除云端消息。第二条只读本机收件摘要，无须提供凭据。

```sh
python3 -IB tools/pull_issue_intake.py --policy /私有配置/云策略.json --credentials /私有配置/云凭据.json --pull-once
python3 -IB tools/zhan_intake_export.py --policy /私有配置/云策略.json --output /个人目录/云端收件.json --confirmations
```

## 源码维护者复验

只在源码工作树运行以下测试。第一条验证错误签名、收件落盘后进程中断、重新拉取和重投去重。第二条对照安装包实际脚本，检查安装版导入和本机自测。两条均不使用真实账号。省略 `--workerd` 时仅做离线协议及存储检查。

```sh
python3 -IB scripts/test_local_issue_intake.py --workerd -v
python3 -IBS scripts/test_installed_issue_intake.py --app /安装位置/zhan-project/start.py --workerd
```

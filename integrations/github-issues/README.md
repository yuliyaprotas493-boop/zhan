# GitHub 新工单收件（可选）

**目前只通过离线验收。** 未部署 Worker，未连接真实 GitHub 仓库、Cloudflare 队列或账户。V9 读取的是本机导出的收件副本。收到工单不代表已规划、已派发、已完成或已获得执行授权。

使用 Linux 项目包时请从[本机说明](local.md)开始。打包后的 Python 工具在 `tools/`，运行时、策略、凭据和收件库请保存在项目包以外。

## 先离线验证

在仓库根目录，以 Node.js 24 和带 SQLite 的 Python 3.12 在 Linux 上运行。测试使用本机随机测试密钥、临时目录和模拟队列，禁止访问真实服务。

```sh
node --test integrations/github-issues/test_worker.mjs
python3 -IB scripts/test_pull_issue_intake.py -v
```

## 数据与授权边界

- 只有在得到仓库管理者和数据所有者授权后，才能配置真实接收。要先确认第三方暂存、可见范围、日志、保留期、重投和费用。一个 Worker 和一条专用 HTTP Pull 队列只接一个仓库。**确认租约会移除云端消息**，不要与其他消费者共用队列。
- GitHub 向 Worker 的 `POST /github/issues` 发送 JSON。绑定名为 `ISSUES`，精确填写 `GITHUB_REPOSITORY`，在 Worker Secret 中设置 `GITHUB_WEBHOOK_SECRET`。GitHub webhook 和本机持有同一密钥，至少 32 字符。示例见 [wrangler.example.toml](wrangler.example.toml)。不要把凭据写进仓库、命令参数、截图或浏览器。
- 只收 `issues.opened`。Worker 验证原始请求体的 HMAC-SHA256，正文上限 65,536 字节，拒绝 BOM 和非法 UTF-8。工单 ID 和编号须为 JS 安全正整数，标题至多 256 个 Unicode 码点。创建时间须带时区，不能超前 300 秒或早于 7 天前。部署后应只订阅 Issues，其他动作及 ping 不入队。编辑、评论、关闭或重开不会同步到这份收件。
- 队列中暂存原始事件及其签名，包括正文和可能存在的个人资料。Worker 仅在入队成功后返回 202。本机每次至多拉取 5 条，租约 60 秒。只向固定的 `api.cloudflare.com` 发出一次 Pull 和至多一次 ACK，不跟随重定向，不使用代理，不自动重试。
- 本机沿用 Orca 的 `issue_event.verify` 和 `issue_event.github_issue_opened_identity`。只保存收件标识、内容指纹、编号、时间及明确获准的标题。独立数据库不会唤起旧版规划器。不要将它放入旧版队列或将网页控制端口开放到公网。

## 本机私有配置

在仓库之外准备个人专用目录。配置目录、全新空收件目录、导出目录均使用绝对真实路径，权限 0700。策略和凭据文件应为本人所有的普通文件，权限 0600 或 0400，不允许链接。收件目录只放此脚本生成的数据库，用本地支持文件锁和同步落盘的文件系统。每个账户、队列和仓库组合单独使用一个目录。

策略文件的以下示例默认禁用且已过期。账户和队列 ID 各为 32 位小写十六进制。按批准范围填写仓库和未来的到期时间（Unix 秒），`ttlSeconds` 按工单创建时间计算，可取 60 至 604800。仅当用户明确允许保留并导出原标题时，才设置 `includeTitles` 为 true。之后关闭此项会隐藏导出的标题，已保存的本机标题仍保留。

```json
{
  "schema": "zhan.github-pull-policy/v1",
  "accountId": "00000000000000000000000000000000",
  "queueId": "00000000000000000000000000000000",
  "repository": "OWNER/REPOSITORY",
  "store": "/absolute/private/received",
  "expiresAt": 0,
  "ttlSeconds": 3600,
  "allowPull": false,
  "includeTitles": false
}
```

仅联网时需要独立私有凭据文件。它是只含 `queueToken` 和 `webhookSecret` 两个字符串的 JSON 对象。前者来自获准读取和确认该队列的最小权限 API 令牌，后者是 webhook 验签密钥。不要混用两者。

## 单次拉取和离线导出

以下第一条命令涉及真实云端读取和确认，**取得明确授权并启用策略后方可执行**。授权到期、配置变化或策略被撤回时停止。将 `allowPull` 改为 false 可停止后续拉取，并在策略仍有效时保留离线导出能力。已经发出的请求无法撤回。

```sh
python3 -IB scripts/pull_issue_intake.py --policy /absolute/private/config/policy.json \
  --pull-once --credentials /absolute/private/config/credentials.json
```

以下命令只读本机收件库，不读取凭据。每次使用全新输出文件名。每页至多 100 条，最新入库的在前，用 `--page 2` 读取下一页。分多页导出期间暂停拉取，以免分页位置变化。

```sh
python3 -IB scripts/pull_issue_intake.py --policy /absolute/private/config/policy.json \
  --output /absolute/private/exports/issues-01.json
```

在 V9 本人空间进入「任务 → 清单 → 外部工单与飞书」，选择导出的 JSON 核对工单和目标话题，再决定是否保存待办。导出文件为 `zhan.github-received/v1`，每条状态是 `received`。仓库代号由小写仓库名计算，可被猜测，副本仍应私下保管。副本本身无法证明来自 GitHub。切勿选择凭据、数据库、队列包络或原始回调。

## 恢复和复查

- 在同一收件目录上一次只能运行一个进程。本机事务落盘后才提交对应租约。按仓库和工单 ID 去重，内容完全一致的重投复用原记录。同一身份正文不同、编号冲突、签名不符、过期和重复租约均不确认。
- 网络超时或异常退出时，先离线导出并核对本机记录。保留原数据库和日志文件。租约到期后仍在授权期内才可重新拉取。无效消息可能重复出现并产生费用，应由维护者按获准的重试或死信策略处理。
- 退出码非零表示未完成或存在未确认消息。不要用空白新库规避冲突，不要把本机记录当作云端 ACK 成功证明。正式验收还须核实实际 API 响应、一次真实测试工单入库、失败重投与撤权，以及云端日志未收集正文或密钥。

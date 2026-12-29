# 第六轮 · V9 从目标到签收与成员经验

延续第五轮 65799b7 和 ../integration/README.md 的组织原则。远端 16 个头与 ../integration/heads.txt 一致。单机项目宿主选择性启用，未改变普通工作台默认执行模式。liveDispatch=false，无额外付费、推送、部署或 main 合并。未测性能倍数。

|职责|本地实现和证据|
|---|---|
|组织与成员|2d3e8e3 固定项目快照、正式成员与任命。只接受授权目标原文，不接受客户端给的路径或审批。|
|独审接入|2bf818f、9f40486 Python 从源文件复算，D 查验预先指定审查者的 Ed25519 分离签名。没有签名时等待。|
|独立验收|f98f854 独立拒绝与重开测试。审查代理另行检查真实 Rust 文件及汇总，签名私钥仅在审查进程中，已销毁。|
|集成|2df822c 负责 V9、服务入口、显式核验、版本签收与可恢复的经验入库。|

## 如何运行

使用第五轮相同的 Rust release 构建和 Python 环境，验签需要 cryptography（实测 50.0.0）。在仓库根执行。下列路径指向另行准备的授权材料、独立审查员的公开身份和新私有工作区，三者必须分离。

```sh
npm ci --ignore-scripts --no-audit --no-fund
npx vite build --config vite.stage-e-genui.config.ts
export PYTHONPATH="$PWD/backend" CONSOLE_CORE_BIN="$PWD/backend/core-rust/target/release/console-core"
export STAGE_E_MODEL_ALLOW_PAID=0 STAGE_E_MODEL_ROUTE_FILE=''
python -m stage_e.project_server --workspace "$WORK" --project "$INPUT" --reviewer "$PUBLIC" --rehearsal
```

只监听本机 8797。审查员 JSON 含 member、instance、family 和 public_key（32 字节公钥的小写十六进制），首次运行固化身份与演练标志。演练证据中的公钥无法用于新签署。真实工作区须用独立新目录并省略 --rehearsal。命令行 --objective 只为同一清单操作设定准确标题。工作区创建 REVOKED 文件可撤回授权。不得在输入目录存放密钥或工作区。

1. 打开 /stage-e-genui.html，在右下角连接，输入 .owner 的 JSON 字符串值。连接成功后进入任务页，在「记一件事」提交「生成项目文件校验清单」。当前仅支持 1–99 个合规普通文件，输入目录不能含隐藏目录、链接或不合规路径。
2. 双击任务。独立审查员从 WORK/private/review-requests 逐份检查原文、来源、候选、历史和真实回执，只对认可的 JSON 原始字节签署同名 .sig（64 字节）。点击「检查独审进度」，新汇总或成员历史变化会产生新的复核请求。审核为外部人工操作，不提供自动代签。
3. 独审通过后可下载完整清单。点击「核验交付」，核对后再明确签收。POST accept 只接收 capsuleSha256，沿用 goal_web 单所有者密钥或同源会话。交接生成新版本时必须重新核验。签收前再次检查真实证据、授权与结算。签收是本地所有者会话记录，无用户个人数字签名。生产用户未签收。
4. 先落盘签收，再按权限写入成员候选经验，失败可点「继续沉淀经验」。重复提交以同成员、项目、证据及模型去重。候选保留方法与适用限制，未自动确认、晋升或复用。

## 已执行的检查

- evidence/browser 保留分阶段截图。Chromium 真实目标 g-f10c933102 输入为 docs/batch2 下 CONTRACT.md 和 ports.json 的副本。两席位执行，汇总负责人另行任命。三个 Rust 回执，五次独审签署（包括两次更新成员历史），下载逐字节一致。先取消确认，检查没有签收文件、成员经验为空，再仅确认演练签收。重启、重连、刷新后仍有三个不同正式成员各一条候选。审查者为独立 GPT 代理，施工为 Rust，未进行两家线上模型的对照。
- 首轮浏览器边修边测。verification-report.json 里的 HEAD 69d2841 是当时尚有集成改动的工作树。最终界面另用 reopen.py 在 390×844 和 1366×900 上验证重连、任务、成果和下载。r6reopen.log 中首次无会话探测 403 符合预期。旧 scripts/test-batch1-v9.py 的三组 Chromium 回归通过。构建及 tsc 通过。
- r6new.log 为 19/19，含 3 项重复挂载回归。包含真实 Rust 和独审拒绝测试，签收故障注入沿用测试专用审核夹具。r6reg.log 是开发期运行的第五轮检查脚本，联合 162/163，连续性 25/25，独立验收 23 通过、2 跳过。唯一失败仍为 origin/task/d3-muse-validation 缺少 7709819，未改断言。各组不累加。
- python docs/batch3/round6/verify.py 可离线核对证据关联与签名，信任起点为包内演练公钥。重开检查用 CHROMIUM_PATH=/usr/bin/chromium python docs/batch3/round6/reopen.py "$WORK" "$INPUT" "$OUT" 8797，要求仅含此类一笔已签收的演练任务。未打包工作区密钥、私钥或会话。
- 后续先解决独审请求分发和进度通知，再做自由目标到获准计划的确认、候选经验确认及跨任务效果复核。现阶段一个工作区一套获准文件快照。未完成通用组织任务放行。回退可切换到 integration/b3-r5，保留独立工作区用于审计，不复用旧服务写入新记录。

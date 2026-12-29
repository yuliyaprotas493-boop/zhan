# ZM-10　从已经记下的原话选工程，确认一次就开工

## 旧版全链回归追记

`628a07ac` 独立安装目录与同提交源码树，按 [130 个模块](acceptance/628a07ac/z10-full-chain.modules) 顺序运行。首轮用时 4924.413 秒，780 项通过 779 项。[原始日志](acceptance/628a07ac/z10-full-chain.log) 第 819 行记录 `test_bounds_and_shared_inspection` 的 JSX 定位返回空列表。该时间段还有本机独审和其他验证任务。原日志没有记录解析进程的退出原因，不能归因为超时。

保持相同提交及断言，失败项[单独复测](acceptance/628a07ac/z10-bounds1.log) 1/1 通过，[所属模块重跑](acceptance/628a07ac/z10-discard-module1.log) 4/4 通过。未修改历史样本和定位预算，不以单项重跑替代全链成绩。

[旧版安装实测](acceptance/README.md)记录一件具体的维护工作。用户想让首次使用说明讲清楚在哪里看成员分工。保存原话后，要找工程、确认打开、再到个人空间寻找一次原话，最后确认交办。总计 6 次点击，2 次确认，1 次重选。原话还被截断，接着询问改字动机。

## 交付条件

- 原件、改动、未改文件、操作起点和终点沿用 [冻结材料](acceptance/materials.json)。用户点「交给工程」→ 已登记的本机文字工程名 →「打开并交办」。此前无扣单、无新任务。用户在同一页看清原话、确切命中、开项原件、工程来源、身份、授权和余额。取消可回原话。
- 切入后自动打开对应工单。原流程完成逐字修改、独立核验、下载与余额核对。保留本人签收权。重启从原话可找回同单。想法仍可只讨论。明确能解析的改词要求不应先被追问动机。
- 当前只处理已开过的本机文字修订工程。普通受托工程、未登记的工程和有争议的原话均不能自动获得权限。不能从推荐、隐藏记录、成本报告、旧任期或过期预览开工。

## 请求和权威来源

使用当前桌面的同源登录和 `/api/stage-e/project-shelf`。在个人空间提供 `commission:true`，可用的原话详情提供 `textRevisionReady:true`。这两项只决定入口可见性。

| POST | 仅接收 | 结果 |
|---|---|---|
| `/commissions/projects` | session、topicId、revision | items 含 id、title、sources、orders、remaining、assigned。另有 blocked 数量 |
| `/commissions/preview` | 上述三项及 id | topicId、revision、text、textPlan 和 project。沿用工程核对凭据、两位公开身份、完整文件清单和逐字修订命中表 |
| `/commissions/open` | 预览请求再加 preview | 用户唯一一次明确授权。目标在两把目录锁下重新核对，沿用个人交办事务，随后返回一次性切换地址 |

原话与版本取自讨论原始事件。预览只用于当前个人空间和工程，覆盖任命、原件、余额、两个程序及安装版本。浏览器不得携带文件、额度、成员指令或改写过的文本。工单继续由现有请求表和委托书负责，个人原话标识不落入工程。未能确认切换时先从个人空间核对，不能盲目重发。普通重开没有代交办的权力。

集成负责人负责以上协议、授权、切换及统一回归。V9 岗位只写现有交互组件和样式。原版和交付用户路径、授权与并发由分开的独审人员复核。回退可在停止本机服务、备份个人资料和各工程后，重开不含此入口的上一版。已经登记的单据仍由普通工程入口处理，不回滚已消费额度或重置原授权。

## 实测与回退

本机集成 `0cc70f60`。安装版 [628a07ac](acceptance/628a07ac/zhan-project-628a07ac.sha256) 与集成树的程序、安装说明一致。程序未代替用户签收。验收对象是从已登记的文字工程选范围、交办、复核、下载和重新找到原单。新建工程、委托普通代码和自由描述需求另行处理。

- [旧版](acceptance/README.md)从原话详情到交办需要 6 次点击、2 次确认、1 次重选。第一次候选缺少暂停说明，[保留首次失败](acceptance/candidate-a0a81abd.md)。`a93db02d` 改正。另做[源文件读取对照](acceptance/628a07ac/z10-scope-before.log)，发现列举和定向预览会先读取无关普通项目的源文件。`73006faf` 在这两个入口核对登记类型后才可读原件，原有范围核验继续生效。[27 项回归](acceptance/628a07ac/z10-scope-fixed.log)通过。读数来自指定文件读取函数，不代表系统调用统计。
- [最终版独验](acceptance/candidate-628a07ac.md)在 1280 像素下 3 次点击、1 次确认、0 次重选，取消与未命中均未开单。确认后无需刷新即得到回件 `g-bad7fc9105`。[另一个独审组](process-review/authority-628a07ac.json)检查 17 项拒绝和并发，两个确认只开 1 单。丢弃成功响应后冷启动找到同单。对比数据为旧版等待 16.499 秒、最终版 19.386 秒。均从进入工单后的等待阶段起算，不含打开和切换耗时。各一次，负载不同，无提速结论。
- 390 像素下[实际回件](acceptance/628a07ac/final1/04-return.png) `g-099fdda172` 切换到任务后等了 18.729 秒才看到下载按钮，见[实测记录](acceptance/628a07ac/final1/result.json)。原件未动，一份独立程序签名。离线复原的两份文档与下载逐字相同，正反补丁均能应用，重开原话找到同单，无模型调用。另单 `g-a35f056730` 在[暂停](acceptance/628a07ac/pause2/paused.png)后刷新、继续，得到同一内容，见[操作记录](acceptance/628a07ac/pause2/result.json)。[交付包校验值](acceptance/628a07ac/zhan-zm10-628a07ac-delivery.sha256)及[验收原始文件清单](acceptance/628a07ac/SHA256SUMS)。
- 工单处理的两份文档均取自 `e3d4bec0`。核对交付后只把命中名册那一句用于现有安装说明，保留 ZM-09 的后续启动说明。已安装的用户可保留原项目直接用旧入口核对原单。不要通过重建项目恢复已用额度。

在仓库根，用同版安装目录、全长提交、ZIP 校验值以及新建私有目录内的结果文件复跑。加 `--pause` 单独验证暂停流程。命令只处理临时空间中的公开文档。

```sh
PYTHONPATH="$PWD/scripts:$PWD/backend" python3 -B docs/batch3/maintenance/ZM-10/acceptance/628a07ac/commission10-mobile.py \
  "$KIT/start.py" "$(git rev-parse 628a07ac)" "$ZIP_SHA256" "$OUT/result.json"
```

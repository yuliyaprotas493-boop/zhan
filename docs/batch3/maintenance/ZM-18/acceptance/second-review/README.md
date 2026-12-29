# ZM-18 修正包独立复测

本记录对应提交 `9bc89ff6d42803967b424368696c5cbb0596a9f9`。对照旧包 `01d740a0e27b37e10ad42dcc0a2e63e3bb3b42f1`，原始基线 `d835f7422de438bc3fedb5a1ecad5baf85ceb10c`。修正包的 ZIP SHA-256 为 `f507c382b396b50247e40fe0e4335b98ccf8c176c3d0e6eeb6f900021687a9ac`。事前检查范围见 [criteria.md](criteria.md)。[实包核对](package.json) 验证 ZIP、清单和安装目录共 259 个文件逐项一致，另核对 16 份关键安装文件与本地 Git 原件。

## 仍会错误扣单的时点

修正包把最后一次双份原件读取放在原话来源检查之后。实测在这次读取期间撤销个人讨论授权，应用返回交办失败，账本却有 1 张原单。换成同一人卸任再任，旧预览仍然交办成功。两种情况都扣除了 1 张额度。见 [三个独立工程的观测值](final-read.jsonl)。

| 工单暂存后、重读复核原件时的事件 | 交办调用结果 | 账本请求 | 原单 | 余额 |
|---|---|---:|---:|---:|
| 撤销本人讨论授权 | 返回错误并回到个人空间 | 1 | 1 | 1 |
| 同一名成员卸任再任 | 成功，进入原单 | 1 | 1 | 1 |
| 停止复核程序 | 返回错误并回到个人空间 | 0 | 0 | 2 |

### 怎样复现

`check_final_read.py` 复用 `check_orders.py` 的完整正常交办流程。在原生 `development_intake._register` 返回后，确认目标数据库处于写事务，且存在 1 条暂存记录。这时等应用真正调用 `service.originals()` 再施加以下事件，保持真实读取和返回值不变。每个情形都使用自己的临时个人空间。

- `discussion` 在本临时个人空间写入 `desk/DELIBERATIONS_REVOKED`，确认真实 `book.authorize()` 已拒绝访问，再继续读取复核原件。直至交办调用退出后才复位。
- `term` 通过原生岗位接口让本临时工程的 `core.engineering` 席位卸任，再由同一成员就任。核实人员相同且任期已变。
- `reviewer` 在本机临时复核程序目录写入原生 `STOP`，验证 `service.available()` 已为假。直到交办调用退出后才复位。

以上属于故障注入，验证检查顺序是否一致，未测自然发生概率。最后一项是有效对照。这个路径结束前复查了程序可用性，所以停止复核程序能如期回滚。

### 处理建议

`development_intake.receive` 第 238 行先调用 `check_source`，第 243 行才执行 `checked_originals`，第 244 行的 `manager.check` 只查工程开发及治理授权。新的双份原件检查期间若个人授权或实际任期变化，原有的 `personal_intake._Connection.confirm` 已执行完，无法撤销目标账本提交。来源数据库在退出时仍可能报告授权错误。

宜先完成新加的双份原件读取，再用已有的 `check_source` 在目标写事务内核对个人授权、原话、成员任期与本次交办范围，然后提交。保留两套原件、两位本机程序与工程授权的核对。不新增事务或自动补单。修正后的预期是三种故障均无请求、无工单，额度仍为 2。

## 原故障复测

[原故障的实测记录](primary.jsonl) 显示，在同一个事务已经暂存 1 条待提交记录后，移走独立复核原件中的未命中文件，应用回到了个人空间。没有请求、原单、待发布记录或重试别名，工单余额仍为 2。旧包在相同条件下登记了原单，余额降到 1。修正包的随包说明书也更新了从原话直接选文件、核对授权范围和中断后先查原单的说明。

核对使用 ZM-10 冻结的两份说明书。先从本地 Git 读取 `d835f742:docs/batch3/maintenance/ZM-10/acceptance/materials.json`，按记录从 `e3d4bec0797afe1fea2bcfe66713ed2d613d039d` 提取两份原文，并核验原件和期望修订结果的摘要。

- 旧包与修正包的 `check_orders.py` 完全相同，SHA-256 为 `7e3f0e190919486a2b58835a9def6cf27f77732c43dd750fbe40ef74b2934bed`。程序在原生的 `development_intake._register` 返回后读取未提交的数据库记录，再暂移 `reference/samples/maintenance/README.md`。在提交方法退出后才复位文件。
- `check_scope.py` 也与原脚本逐字节相同，SHA-256 为 `ede851c7c0373ee8fb9537dffde94f077bca894467db54530157332c2dbe7e88`。单独检验未确认的原话、工程、程序身份和逐文件的内容授权。

[其余四项对照](controls.jsonl) 与旧包的原始计数相同。暂缺施工原件、停用施工程序、停用复核程序时，均回到个人空间，无请求、原单、待发布记录或重试别名，余额 2。正常交办则只有 1 条请求和 1 张原单，余额 1。

[首次授权用例](scope.jsonl) 的 65 项拒绝或故障中断和 6 类正向对照均与原包记录一致，未确认不建工程、不扣单。两次生成的临时程序身份分别核对过。首次发布前中断、重新登记、更换同一程序角色的实际公开身份、暂存后暂停、变更未命中文件的字节而保持大小不变、原话等义改写等均符合预期。

[旧受托工程路径](legacy.jsonl) 仍可从原话正常交办。没有开启接收或本机程序，一条请求对应一张单，余额 1，原话能指向原单。未在此分支新增程序权限。

[中断恢复](recovery.jsonl) 与原包观测值一致。开项后正式交办前变更任期、已登记工程暂存后撤销来源授权或安装校验不可用时均未扣单。提交后、工单指针发布前中断时，登记仍占一单，重开恢复同一工单，余额 1，无重试别名。**时点不同会影响结果**。在暂存一完成就撤权时，后续的来源检查能回滚本次请求。等双份原件的最后一次核对开始后再撤权，就出现前述失败仍扣额的问题。

## 复现范围

原包原生建立临时个人空间、程序身份、独立工程、两套原件和真实 SQLite 账本。登记和校验沿用安装包各自的本机子进程与自动清理目录。用进程内回调替代 HTTP 监听和浏览器导航。未触发自动派工、模型、网络、计费、真实身份、部署、远端操作或签收。不构造已签署交付。返工路径在 `owner_return._commit` 新增了对两套原件的复核，位于退回记录、后继工单入账的同一事务内。该分支只核对代码，未运行受签署条件限制的真实退回路径。浏览器、交付与其他通知问题另行计证。


### 本地串行复现命令

使用安装包所需的 Python 和本地仓库，`ZIP` 指向对应归档，`KIT` 指向原样解包后的 `zhan-project` 目录，`REPO` 指向含上述提交的本地仓库。将 `ZHAN_AUDIT_DIR` 设为本人新建的空目录，权限 700。在证据目录执行以下命令。

```sh
set -eu
umask 077
export ZHAN_AUDIT_DIR
nice -n 15 python3 -IB verify_package.py "$ZIP" "$KIT" "$REPO"
nice -n 15 python3 -IB check_orders.py "$KIT" "$REPO" withdraw-reference
nice -n 15 python3 -IB check_final_read.py "$KIT" "$REPO" discussion term reviewer
nice -n 15 python3 -IB check_orders.py "$KIT" "$REPO" withdraw-source stop-review stop-edit control
nice -n 15 python3 -IB check_scope.py "$KIT" "$REPO"
nice -n 15 python3 -IB check_legacy.py "$KIT" "$REPO"
nice -n 15 python3 -IB check_recovery.py "$KIT" "$REPO"
sha256sum -c SHA256SUMS
```

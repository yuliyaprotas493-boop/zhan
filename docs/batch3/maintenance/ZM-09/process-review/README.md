# ZM-09 续修权限与额度独验

## 测试范围

以 8fcb51e4 的[冻结材料](../acceptance/README.md)为准。独立检查普通工程入口、已核验母版的授权范围、创建并发、旧预览失效、工程额度和版本来源。首版与续修版的完整两次交付由另一组验证。本组仅创建和重开续修工程，不在续修工程交办、签收或开启经验。

两种入口分开检查。普通工程用临时个人空间、真实桌面和普通岗位登记，在工程与个人空间分别请求版本入口。不得出现版本许可、预览或切换。普通重开应仍只有一张原单，剩余一张额度，来源保持为空。

实包测试复用已核验的测试账户流程 test_zhan_version_baseline_qa.py。全新临时 HOME，冻结的公开文档，工程名明确含“隔离测试账户”。安装包 ZIP、解压条目和版本必须先核对。首张工单的自动报告、原话、原件、完整试用包、修改前后包、独审验签和离线还原必须全部通过。未签收时不能预览。此前任一断言失败即停止。只在该临时样例中调用一次 fixture_accept_once，不读取或代签任何真实用户记录。

## 预置判据

- 新工程的来源要对应首单工程 ID、标题、工单号、独审试用标识、胶囊和完整试用包摘要。角色与原工程一致。两套开项文件都应逐字节等于 first，不能退回 original。
- 先预览再返回个人空间，重开首单工程。在新授权上下文中，旧预览仍须被拒绝。改变标题、工单、试用标识、胶囊或追加订单额度，均不能沿用预览创建。
- 有效预览后暂时移走首单工程的原始对照文件 reference/samples/README.md，创建必须拒绝，不可自动补写。恢复后重新核对范围。
- 使用同一有效预览同时提交两次，只有一次成功，另一次被明确拒绝。核对工程清单、实际两个目录、续修来源和重新打开后的台账。首版签收字节不变，原工程额度剩余 1 张，续修工程上限 1 张且尚未花费。两边均无复用或退回。
- 实包首单使用安装应用界面，续修权限专项使用同一临时桌面的同源业务请求，切换沿用真实一次性地址。不保存请求会话、预览票或启动地址。

## 第一候选实测 0b0e285c

af6e9fb0 的测试断言不变。独验工位合入 0b0e285cb2d7c89884a7eca9d58c15f41cbaf370，包 SHA-256 为 `84c059c8a28ee2aee36504ba621e6e7b277365affad4b5f8091d229a2f7ca6ed`。普通工程及个人桌面用例 10.653 秒，退出 0。普通重开后仅原单一张，未授予续修能力。

[实包中断原始记录](authority-0b0e285c.partial.json)来自全新 HOME 与 Chromium 156.0.8078.79。工单 g-a8776143e9 的完整试用副本只与 first 相同。三个下载及离线验签还原通过，未签收预览返回 409，临时账户对这一份隔离样本签收一次。旧预览、变更标题、错误工单、错误胶囊、增加额度和暂缺原始对照各返回 409，错误试用标识返回 403。对照文件恢复后重新预览成功。

两次同时确认同一预览，一次成功，另一次返回 403。并发失败应表示切换冲突，不能提示用户授权失效。保留预先设定的 409 断言。JSON 由基线夹具在断言抛出后保存，尚未向结果写入 concurrentCreate。以下为控制台末尾摘录。

```text
中断时的操作 ['launch'] 拦截 []
  File "/opt/zhan-history/site-06/scripts/test_zhan_version_authority_qa.py", line 178, in scenario
    child, row["concurrentCreate"] = w.move(CREATE, submit, "project", copies=2)
  File "/opt/zhan-history/site-06/scripts/test_zhan_version_authority_qa.py", line 64, in move
    assert codes == ([200, 409] if copies == 2 else [200]), codes
AssertionError: [200, 403]
```

应用退出 0，测试退出 1。未完成新工程唯一性、重开和额度断言，不能据此判定这些项目通过。测试账户随临时目录回收，无真实用户签收。

### 复跑

在仓库根目录执行，输出名必须未被使用。实包命令每次建立全新隔离账户，只对通过全部前置核验的首单样本执行一次夹具签收。

```sh
source /workspace/scratch/envz
export PYTHONPATH="$PWD/backend"
W=/opt/zhan-history/site-09/childwatch.py
nice -n 8 python -B "$W" python -B -m unittest -v stage_e.test_version_authority_qa.Ordinary
APP=/opt/zhan-history/site-10/zhan-project-0b0e285c/zhan-project/start.py
D=docs/batch3/maintenance/ZM-09/process-review
nice -n 8 python -B "$W" python -B scripts/test_zhan_version_authority_qa.py \
  "$APP" "$D/repeat-0b0e285c.json" 0b0e285cb2d7c89884a7eca9d58c15f41cbaf370 \
  84c059c8a28ee2aee36504ba621e6e7b277365affad4b5f8091d229a2f7ca6ed
```

## 修补复测 e3d4bec0

**续修入口、创建授权、并发和额度独验通过。** 复测保持 af6e9fb0 两个测试文件及并发断言原样。新建隔离 HOME，包校验通过。应用与夹具均退出 0，[实包结果](authority-e3d4bec0.json)记录首单、独立核验、拒绝请求和子工程来源。

| 检查 | 实测 |
| --- | --- |
| 临时首单 g-567b8a0804 | 三项下载成功，试用副本仅匹配 first，验签与离线还原成功。未签收预览 409，之后由夹具签收该隔离样本一次 |
| 切回重开后沿用上次预览 | 409 |
| 修改标题、工单、胶囊、增加额度 | 均为 409 |
| 修改试用标识 | 403 |
| 预览后原始对照暂缺 | 409，未补写。原样恢复后重新核对成功 |
| 两次同时确认 | 200 与 409，只有一次返回启动地址，仅登记一个新工程 |
| 子工程及再次打开 | 完整原件、独立对照逐字节匹配 first。父工程、原单、试用标识、胶囊和试用包摘要均一致。上限 1、剩余 1、工单 0 |
| 父工程和签收 | 上限 2、剩余 1。原件与签收记录字节不变，无退回或复用 |
| 普通工程与个人桌面 | 9.492 秒，退出 0。没有预览或创建能力，原单重开无副作用 |

复跑实包时沿用上节环境变量，替换命令如下。

```sh
APP=/opt/zhan-history/site-10/zhan-project-e3d4bec0/zhan-project/start.py
nice -n 8 python -B "$W" python -B scripts/test_zhan_version_authority_qa.py \
  "$APP" "$D/repeat-e3d4bec0.json" e3d4bec0797afe1fea2bcfe66713ed2d613d039d \
  29d470980c34004d9f1789ab6727e82a78b236063991230b3db6287eaa955462
```

实包命令行帮助未列续修子命令。没有另行启动未连接个人空间的命令行工程、演练或多设备环境。未测预览期间实际调换岗位、撤销成员任期、崩溃恢复、界面续修按钮交互及续修交付回退。两轮均用全新临时账户，每轮分别核验并签收一份公开测试样例，均未签收真实用户成果或子工程。第二版交付的累计字节核对和整体发布另行裁决。

# ZM-07 独立进程核验

## 首轮复现

施工版 a3c92d8145f1fabb613a7c9a184c907d2845115d，首轮独验 6f8973c419f753449bab5e7f7d11eea1bc40aa5d。以下命令在相应提交的仓库根目录执行。测试仅使用临时合成数据。

```sh
source /workspace/scratch/envz
export PYTHONPATH="$PWD/backend"
nice -n 8 python -B /opt/zhan-history/site-09/childwatch.py python -B -m unittest -v stage_e.test_continued_authority_qa.Draining
```

首轮 3 项耗时 5.554 秒，退出 1。锁互斥、旧批次隔离通过。最后一笔写入的计数断言失败。

```text
FAIL: test_stop_drains_and_counts_final_write
AssertionError: Tuples differ: ('stopped', 0) != ('stopped', 1)
```

用临时个人空间、真实 Supervisor、Journal 和一对本机套接字，在替代的启动方法内等待断开。停止时先观察到许可已失效、请求仍未返回。释放屏障后，替身在隔离样本目录写入进度读取器所需的两份合成 JSON，随后退出。工程进度为 (1, 0)，停止返回 0 件。该测试只验证计数与时序，未执行工程核验或生成签名。没有向运行中的工程添加任何回件。

## 实包环境

首轮使用安装包 zhan-project-a3c92d81.zip，SHA-256 为 `58da9e834eaa35cd485e2e75b860e289058a27af297189fedffa32b4c2bd309b`，同目录校验清单验证通过。复用本机临时项目夹具登记两岗、单份 note.txt 与一个已发工单，实包运行岗位及无端口续办子进程。禁止模型调用，不代签收，不连接外部服务。

- test_revoked_and_paused_before_handoff 和 test_stop_after_checkout_and_foreground 共 77.782 秒，退出 0。预览后撤回工程开发权限、撤回讨论权限或暂停，均无法交还续办。工单共享锁固定已取单、未提交时点，第二个工程锁被拒。停止排空后可重开，原工单重试同号，额度仍为零，未写入签收、停工或暂停。
- 第二轮两项共 144.217 秒，退出 1。先测 test_reappointed_seat。用工程实际岗位登记接口让施工席位同一人离任再任，原委托在 Development.current 判为无效，Site 也拒绝继续；然而最后的旧预览交还断言失败，未抛出 ValueError。问题在许可签发。没有证据表明旧任期已经产出候选件。复跑时加上测试后清理，避免该许可影响下一项。
- 同轮 test_restart_after_candidate 通过。在原候选件发布后关闭 Supervisor，再以同一安装版本重启许可，检查原单试用请求。收回续办后候选件唯一且字节相同，委托号、派工单和额度不变。该检查没有要求试用请求必须在重启后才生成。

## 修补复测

独验增量 4b038733 保留同步屏障，在隔离替身退出前调用实际的 Journal.observe。真实子进程代码在运行窗口退出后、释放工程锁前执行相同方法。beb299a4 上 Draining 4 项 13.074 秒，退出 0。回件数为 1、终态仍为停止，过时观测及重复观测均未多计，回件引用与工程胶囊不符时拒绝更新。版本差异用合成版本标识检查，未安装历史版本降级。

以下命令复跑指定组，Installed 使用实包，未设置环境变量会被跳过。最初两条较长的测试名在夹具生成工程标题时超过 40 字，已缩短名称重跑，未将那次登记错误计入产品问题。

```sh
source /workspace/scratch/envz
export PYTHONPATH="$PWD/backend"
export ZHAN_QA_PACKAGE=/opt/zhan-history/site-10/zhan-project-a3c92d81/zhan-project
(cd "$ZHAN_QA_PACKAGE/.." && sha256sum -c zhan-project-a3c92d81.sha256)
nice -n 8 python -B /opt/zhan-history/site-09/childwatch.py python -B -m unittest -v stage_e.test_continued_authority_qa.Installed
```

35f39acc 上复测 test_reappointed_seat 及 Draining 四项，5 项共 35.780 秒，退出 0。相同人员的新任期不再接受旧预览。此轮只用 a3c92d81 实包完成登记和安装版本校验，预览交还用修补后的工作树代码，未启动旧版续办子进程。

## 完整修补包与意外终止

完整安装包对应 de129cf7ba9bac90fdca977dfc5f80b0c3ad94db，ZIP 的 SHA-256 为 `fc65a175b62634428557e790675e2099ddd9b83a84aa909de0fd62c0c8c208e7`，同目录清单校验通过。工作树合入 35f39acc，后续 de129cf7 仅修改界面。逐字比较了两边的 continued_projects、continued_worker、project_continuation、development、work_site、text_service、auto_flow 七个模块。

```sh
source /workspace/scratch/envz
export PYTHONPATH="$PWD/backend"
export ZHAN_QA_PACKAGE=/opt/zhan-history/site-10/zhan-project-de129cf7/zhan-project
(cd "$ZHAN_QA_PACKAGE/.." && sha256sum -c zhan-project-de129cf7.sha256)
T=stage_e.test_continued_authority_qa.Installed
nice -n 8 python -B /opt/zhan-history/site-09/childwatch.py python -B -m unittest -v \
    "$T".test_abrupt_parent_exit "$T".test_new_order_invalidates_preview "$T".test_reappointed_seat
```

意外退出测试只创建一个临时桌面监督者，用 Popen 直接保留其句柄。它调用真实安装包，将自己的续办进程号和临时目录写给测试夹具。候选件落盘后，先确认续办进程仍在和工程锁被占用，仅对测试自有桌面监督者的句柄发 SIGKILL。Linux pidfd 只观察续办进程退出，childwatch 回收本次调用的后代。随后核对锁、许可、派工单、候选件和额度，再让同一安装版本推进到重启前还不存在的下一份记录。若原试用请求已存在，则等下一份独审决定。最后按重开路径收回许可，核对无重复候选件或签收。

上述三项 64.865 秒，退出 0。候选件唯一且字节未变，原授权下产生了重启前不存在的下一份记录，正常收回后许可为 stopped。测试只对自己记录的空临时目录执行清理，未假设应用在 SIGKILL 后能自行删除临时目录。另两项确认给同一工程新增第二张工单后旧预览无法签发许可，两张工单额度只各扣一次；同一人免职再任后的旧预览仍被拒绝。没有对用户工程发单，也没有生成或代签本人决定。

在相同环境中复跑另外三项。

```sh
nice -n 8 python -B /opt/zhan-history/site-09/childwatch.py python -B -m unittest -v \
    "$T".test_revoked_and_paused_before_handoff "$T".test_stop_after_checkout_and_foreground \
    "$T".test_restart_after_candidate
```

这三项共 55.277 秒，退出 0。与首轮结果一致。在途取单时停止后能重开同单，没有新增停工、暂停、签收或重复扣额。

## 代码审阅与范围

- 从 a3c92d81 的差异核对普通返回仍用原参数。工作区切换先关闭新请求入口，等待已进入的非事件请求退出，再按工程重开收回旧许可。停止指定精确版本，收尾观测限定为该工程最新一条许可。停止与重开在同一工作区并发的顺序来自代码审阅，未以浏览器同时发送两条请求。
- 旧工程无续办库时直接返回，不建库、不启动队列。个人列表投影仅含 id、title、revision、orders、returned、phase。当前安装版本与许可不符时不启动工作进程。未实做旧包降级后再次升级。
- 序列调度使用单个监督线程，单工程运行锁与前台使用同一路径。实测第二次取得同一锁失败。未进行多工程长期公平性、64 张上限或资源耗尽测试。
- 限本地测试工单、SQLite 台账和进程边界。没有验证浏览器呈现、最终三份交付物、真实用户判断、整机掉电、跨设备恢复或逐条系统调用故障。最后一次写入与停止交错计数由隔离夹具验证，未在实际完整交付的瞬间强行触发停止。

## 独立裁决

**本次工程进程与权限范围通过。** 首轮发现的停止少计、任期变化后仍接受旧预览两项均有针对性修补和复测。施工提交 35f39acc 对应的后端通过 4 项隔离核验，完整安装包 de129cf7 的 6 项进程与工程核验分两组通过。测试文件以 fe78b09a 为准。浏览器、冻结字节及整体发布另行裁决，本结论不构成本人签收。

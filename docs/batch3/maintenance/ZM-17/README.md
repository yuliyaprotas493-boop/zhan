# ZM-17　在原话交办时选好接收回件

在第 16 张维护项目的[实际交办](../ZM-16/intake/zm16-opening/sent.json)之后，个人空间已知道这件事交给了谁。要让应用接收回件，还须回到原工程，打开[另一处授权](../ZM-16/intake/zm16-receive1/05-grant.png)。任务由研发团队据此提出。保留只交办的选择。

## 范围和验收

基线 `653e19c4`，安装包 `f8aff785`。只涵盖在个人空间将已保存的原话交给普通受托工程。以下五项分别以真实结果记录。

1. **核准范围**。新建和已有工程都显示原话、原件、人员、剩余额度、本批已有单数和本次交办后的上限。明确本机应用关闭后的行为，明确作者、独审与最终签收各由谁负责。无预选。旧版授权、纯打开和本机文字工程行为保持原样。
2. **交办**。用户明确选择接收后，通过原有交办事务发单并返回个人空间。只开一张原单，重复要求归到原单时不重复消耗。两种选择的凭据不可互用。过期、撤权、换任、余额或批次变化必须拦截。发单已落账而接收未生效时，引导先核对原单，禁止自动重发。
3. **接收**。延续已有工程批次授权，纳入本次交办及核对时的旧单，不接收后增的其他单。不扩大执行范围，不签字，不调模型。应用重启后继续，手动停止后保持停止。
4. **核实结果**。真实安装包、真实浏览器验证新建和已有两种入口。记录对照操作数、首次交回、回到原单、跨工程隔离和停止。既有工程作者和独审方各自使用独立目录。保留失败记录。
5. **集成**。施工和验收分离，复跑旧路径，交付可核对的包、校验和、记录及回退方法。用户本人决定是否签收。

首轮候选不包含 ZM-11 和 ZM-16 的待审界面改动。后续合入独审合格的代码须重新验包。

## 原版与退回记录

[独验冻结条件](acceptance/baseline/criteria.md)和[四项原版实际操作](acceptance/baseline/baseline.md)使用 Chromium 156，1280 × 900 和 390 × 844。旧版从已保存的原话到交办、接收并返回个人空间，已有工程 7 次按钮、新建 8 次，其中各 2 次执行确认。新建另需 2 项填写和 3 次选取。各一张工单，真实领件、交回、查看试件，停在等待独审的状态。没有调用模型或替用户签收。

首轮接口 `2eabce3d`，交办和台账 `a7c1a9da`，界面 `c102154e`。首个合并候选 `49352bed` 的[安装包用例](acceptance/first-build/zm17-candidate01.log.gz)通过 5 项。**独立审查退回此版**。详见[复现资料](acceptance/first-review/README.md)，独审方使用实包、真实临时身份、锁和账本，替换了传输和排队，未将进程内注入当作普通页面操作。

| 退回原因 | 修正范围 |
|---|---|
| 旧预览在用户手动停止后仍能覆盖旧单 | 核对前一授权的版本和状态，交接时核对被停的同一授权，在写锁下再查一次 |
| 首次创建日志时中断，留下空文件，其他工程也无法重开 | `01657706` 先创建完整空表，一次性发布。陌生旧库、孤立日志不覆盖。无记录的空表不显示已有续办 |
| 工程讨论授权在开项后撤销，本次仍扣了单 | 在交办事务内同时复核个人与工程授权，失败时回滚本次扣额 |
| 旧单换任后仍提供接收，发单后才发现任期失效 | 预览、交接和执行复用同一旧单任期核对。新建工程仅接受创始任命，第一次发单也不接受同一人新任期 |

[原路径](acceptance/first-build/zm17-oldpath01.log.gz)在第一个合并候选前通过 24 项。台账修正过程中保留了 [7 项](acceptance/first-build/zm17-ledger01.log.gz)、[9 项](acceptance/first-build/zm17-ledger02.log.gz)和[错误指定测试类](acceptance/first-build/zm17-ledger03.log.gz)的记录。改正测试类名后[14 项通过](acceptance/first-build/zm17-ledger04.log.gz)。各轮有重合，不累加，也不代表新包已验收。

## 修正候选

修正包 `d835f7422de438bc3fedb5a1ecad5baf85ceb10c` 的 [ZIP 校验值](acceptance/second-build/zhan-project-d835f742.sha256)为 `c62238e8c4fa1591f40e5b111fa43bc854ccbcd923da0580adbc48c6932edb8b`。[构建](acceptance/second-build/build-d835f742.log.gz)使用冻结依赖与离线 Rust 工具链，四份本机可执行文件均与工作区基准一致。Vite 提示主脚本压缩前超过 500 kB，构建及解压检查通过。

| 检查 | 结果 | 用例或范围 |
|---|---|---|
| [本次交接](acceptance/second-build/zm17-candidate02.log.gz) | 10/10 | 新建、原单、重启、停办、换任、交接失败及原单核对 |
| [原交办](acceptance/second-build/zm17-eng15.log.gz) | 5/5 | 包括切换中断、撤权和大文件 |
| [原接收](acceptance/second-build/zm17-relay13.log.gz) | 4/4 | 回件提前抵达、双工程、停止、两轮交办 |
| [续办与任期](acceptance/second-build/zm17-journal2.log.gz) | 34/34 | 三个模块，含实包子进程检查与隔离的事务、撤权和任期用例 |
| [客户端及离线弹层](acceptance/second-build/zm17-client2.log.gz) | 通过 | 4 份 TypeScript 脚本和 Chromium 320、390、1280 像素，组件数据为测试输入 |

[独立工程复核](acceptance/second-review/README.md)用相同的 13 组检查再测修正包，再补 7 组。旧预览无法覆盖用户停办，授权改变时已暂存的单据可回滚。没有接收授权的两次普通交办只产生两单，没有续办库。首库发布中断后可再次核对原单。**已损坏的旧库仍要核实原记录，不自动覆盖**。独立人员复核安装包 259 份文件和 9 份 Git 入口，集成人员另以 `python3 -IB verify_results.py` 复算其独审记录。该部分仅针对交办和接收权限。

复测时先检出上述候选，`KIT` 指向其已解压的 `zhan-project`。在仓库根目录使用配置好本机运行内核的测试环境运行以下命令。

```bash
python3 -IB scripts/test_zhan_direct_receipt.py "$KIT"
python3 -IB scripts/test_zhan_engineering_handoff.py "$KIT"
python3 -IB scripts/test_zhan_commission_relay.py "$KIT"
ZHAN_QA_PACKAGE="$KIT" PYTHONPATH="$PWD/backend" python3 -B -m unittest -v \
    stage_e.test_project_continuation stage_e.test_continued_authority_qa members.test_studio
for component in EngineeringCommission ProjectShelf ProjectContinuation IdeaCommission
do
    node "src/stage-e-genui/test$component.ts"
done
python3 -IB scripts/test_zhan_receipt_choice_view.py
```

# ZM-19 独立工程复核

**结论为暂缓验收。** 两条中断路径分别造成重复复制和无法续传，正常签收过的工单还可能被提示需要核对。此结论只适用于下列候选。复核者未参与这版施工，属同家族独立上下文工程复核，未代产品独审或本人签收。

| 对象 | Git 提交 |
|---|---|
| 基线 | `b29ae860a77c7e9936c0b17bdc768b2795a60a25` |
| 复核候选 | `04843a4c984d11386742b3911455d06ef9770a88` |

核对候选与基线的变更，按 AGENTS.md 对受影响代码逐文件注入工部规则。行号均指上述候选。契约取自 `docs/batch3/maintenance/ZM-19/README.md` 第 9–13、24–27 行及其 `acceptance/baseline/freeze.md` 第 12–16 行。下文 Python 文件除 scripts 目录外均相对 backend。

## 需修正

1. **原目录丢失仍会再建副本，阻塞。** 在 `verification/review_inbox.py` 第 118–125 行，目录已改名发布而独审本地 trial.json 尚未写入。进程此时中断，若原副本被移走，第 57–58、94–104 行的绑定仅能确认收件根路径和试件摘要。重开见目标缺失，又无 trial.json、本地回执或工程回执，遂再次复制。单元复算在 trial.json 写入前停止，原目录未动时复用同一 inode，移走后则并存两个 inode 不同、内容完整且相同的目录。该观察只证明多复制，无签署或重复记账。建议在发布前持久记录已备妥的暂存目录及其身份。续办时只允许原暂存目录或同一目录改名后的目标，二者都不在时要求人工核对。回归应覆盖中断后原样续办、原目标移走、改动、同路径替换四种情况。
2. **具名临时文件阻止后续恢复，阻塞。** `stage_e/local_project.py` 第 35–63 行在匿名临时文件不可用时退回具名临时文件。若单文件同步完毕、改名前进程退出，清理逻辑不执行。重启时 `stage_e/work_inbox.py` 第 35–53 行续用同一暂存目录，补齐正常文件后还剩一个随机文件，精确比对失败。复算在子进程中关闭 O_TMPFILE 分支，在 README.md 改名前退出，随后两次续传都报 Mismatch。对照组在整目录改名前退出，重启一次即可完成。建议将具名临时文件放在同一卷、该次传输独占、材料子树之外的受控区域，保留完整比对。避免按文件名前缀删除用户资料。
3. **签收完结项误报，静态确认。** `verification/review_inbox.py` 第 29–43、136–145、181–185 行对全部登记项先进入 `stage_e/engineering.py` 第 254–258 行。默认 Site 未签收，`stage_e/work_site.py` 第 157、195–200 行发现 acceptance.json 即拒绝，从而给正常签收过的单子也报 attention。可按 `scripts/zhan_project.py` 第 263–268 行，在同一工单锁下复核已签收记录和实际委托，再对已完成的单返回 skipped。签收未决或记录异常仍须提示核对。

## 其他核对结果

- **授权和原件。** `scripts/zhan_project.py` 第 113–119、318–321、341–344 行仅在独审方明确发起时进入新命令。`verification/review_inbox.py` 第 154–165 行核角色、目录、工程和原件。`verification/project_review.py` 第 73–87 行复用独立原件和变更合并，未修改的文件也在内。第 90–103 行手动 inspect 不发布领件记录。新路径没有执行试件、模型、裁决、交付或扣额调用。
- **轮次与重开。** 批次快照保存工单、委托摘要和轮次，轮询不扩单。工单锁内检查当前轮、本人退回、审查痕迹和领件目录。见 `verification/review_inbox.py` 第 29–52、74–79、136–151、166–193 行，`stage_e/work_site.py` 第 144–152、243–265 行。原有授权和任期由 `stage_e/engineering.py` 第 63–67 行及 Site.current 复核。等待参数限制轮询时间，工单锁和目录锁另有等待，命令总耗时可超出参数。
- **回执与优先级。** `stage_e/work_order.py` 第 189–210 行复核工程、委托、工单、轮次、试件和独审人。`verification/review_inbox.py` 第 106–133 行在正式发布前重读试件、两份原件和权限。`stage_e/work_site.py` 第 322–379 行、`stage_e/development_view.py` 第 22–37、161–234、276–291 行使有效决定、核账中断、证据不足及已派发状态优先于普通领件。未实测异常领件文件与上述状态同时存在时队列的表现。
- **口径。** `scripts/zhan_project.py` 第 297–304 行、`src/stage-e-genui/v9/IdeaOrders.tsx` 第 27–35 行区分接件等待实测及已派发等待回执。建议 `docs/batch3/maintenance/README-project.md` 第 251–255 行将中断申报的“独审方已接件”限定为审阅已派发、有 trial.assigned，避免把等待实测理解成模型已调用。
- **设计对照。** 参考同单 `acceptance/upstream/README.md` 中 Symphony 的旧轮次隔离、DBOS 的指定对象恢复及 Temporal 的观察与发布分离，亦对照 `acceptance/organization/organization.md` 中 Paperclip 的复核状态和 OpenAI Agents SDK 的身份绑定。本次只读已有对照，没有重新联网或运行上游代码。

## 隔离复算与边界

在受信 Linux 上从本目录运行，脚本从本地 Git 对象取出固定候选的 Python 代码与接口定义，临时目录随运行结束清理。

```sh
sha256sum -c SHA256SUMS
python3 -IB reproduce.py /opt/zhan-history/site-11 | diff -u check.json -
```

`reproduce.py` 第 17–56 行仅以两个合成文本和内存替身隔离目录发布步骤，跳过上游工单和身份校验，拦截在签字步骤前。第 57–86 行仅调用复制函数并在临时子进程设置中断点。check.json 中 moved_duplicate 为真，fallback.resumed 两项均为假，代表候选缺陷已复现。没有签署、使用真实身份或工单、运行试件、联系外部、发起模型、推送或部署。

未做真实安装包、浏览器、并发双领件、签署验证、撤权换任、本人退回后再交办、断电或整机重启试验。静态核对与文件单元复算不替代上述验收。后续修正版须另记提交和结果。

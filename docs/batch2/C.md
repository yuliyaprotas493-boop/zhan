# C · 固定成员与控制权交接

**保留已经完成的工作，继续原工位。** 先读同目录 [CONTRACT.md](CONTRACT.md) 和 [ports.json](ports.json)。这是公共接口补充指令，不要求重建、清空或变基。原私有实现优先加薄适配。立即开始真实源码开发与测试，不等待别路。

## 基线与工作区

- 仓库 https://github.com/yuliyaprotas493-boop/zhan ，研发基线 dev/zhan-unified-batch1-e12c078 的 `0f057e5533f7ca0a09e28d92e3fa2f5d429059e6`。唯一施工分支 `dev/batch2-c-members`。检查 git status -sb、git log -3 --oneline、git merge-base --is-ancestor 0f057e5533f7ca0a09e28d92e3fa2f5d429059e6 HEAD。已有分支先核对祖先、未提交修改与远端差异；新开工从固定提交创建。基线不符保留工作，在独立工作区处理并报告。不得从文档分支施工或合入文档分支。
- 阅读基线 AGENTS.md、[第一批记录](https://github.com/yuliyaprotas493-boop/zhan/blob/0f057e5533f7ca0a09e28d92e3fa2f5d429059e6/docs/batch1/第一批研发与验收记录.md)、[统一总纲](https://github.com/yuliyaprotas493-boop/zhan/blob/e12c078b413933845f2184e72abe654e821a6a87/docs/下一代统一架构与开发总纲.md)第 3、7 节及本工位相关总纲。历史实现先核实再复用。目标是同一真实目标可追溯、可恢复、可验收。
- 独占写入范围为 backend/orca/bot_continuity.py、backend/stage_e/handoff.py、backend/stage_e/continuity/ 内身份与接手逻辑、backend/members/。handoff 仅改成员与接手，不改判定规则。 另可在自有 Python 模块测试目录新增文件名含 batch2_c 的专用测试。 其余只读。已有越界编辑先隔离差异，交总集成者裁决，不覆盖他人工作。

## 施工任务

区分持久 Member、岗位 Seat、任命 Assignment、运行 Runtime、模型与临时工。复用 cold_handoff、continuity、原任务证据。成员档案只拥有身份和责任履历，经验保存可撤销的证据引用，避免复制任务、上下文和支出账本。

实现 members.port。覆盖诞生、启用、休眠、恢复、调岗、暂停与退役。无任务不养推理进程。对同一单元原子领取、代次交接、过期拒发、迟到归原主。history 覆盖临时执行者、历任参与者及可核实的实际模型家族，缺失标未知。给出可投影的当前动作、回执、阻碍与履历。

本端口 `members.port`，操作为 acquire、check、handoff、release、history。实现 build_port(*, root, deps) 与 handle(message)，用 ports.json 的本工位样例做格式对照，不要把样例硬编码为业务结果。

## 准入与交回

让同一成员完成任务后关闭进程、更换模型适配器再接第二个任务。双进程同时接手仅一方成功，旧主迟到无新控制权。覆盖跨项目、调岗撤权、经验纠正、临时回收和退役后追溯。提供身份不变与运行实例变化的记录，区分真实运行与模型替身。

只用临时目录、隔离账本、本地测试数据。禁止动 UI、生产数据、密钥、真实付费服务、部署、合并主线或强推。不得降低隔离、修改原断言换通过。单个新增源码文件遵守仓库行数和体积门槛。公共 HTTP、前端、跨域接线、冲突裁决由总集成者完成。

仅提交自己的分支，有授权与写权限时推送该分支，否则交付从固定基线导出的 git format-patch。交回分支名、完整基线与最终 SHA、文件清单、契约版本、依赖及接线点、测试命令和实测、失败与未测、切回步骤。无须等待常规决定。未接通和测试替身须标明。

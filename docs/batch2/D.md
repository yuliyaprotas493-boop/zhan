# D · 意图、证据与独立审查

**保留已经完成的工作，继续原工位。** 先读同目录 [CONTRACT.md](CONTRACT.md) 和 [ports.json](ports.json)。这是公共接口补充指令，不要求重建、清空或变基。原私有实现优先加薄适配。立即开始真实源码开发与测试，不等待别路。

## 基线与工作区

- 仓库 https://github.com/yuliyaprotas493-boop/zhan ，研发基线 dev/zhan-unified-batch1-e12c078 的 `0f057e5533f7ca0a09e28d92e3fa2f5d429059e6`。唯一施工分支 `dev/batch2-d-verification`。检查 git status -sb、git log -3 --oneline、git merge-base --is-ancestor 0f057e5533f7ca0a09e28d92e3fa2f5d429059e6 HEAD。已有分支先核对祖先、未提交修改与远端差异；新开工从固定提交创建。基线不符保留工作，在独立工作区处理并报告。不得从文档分支施工或合入文档分支。
- 阅读基线 AGENTS.md、[第一批记录](https://github.com/yuliyaprotas493-boop/zhan/blob/0f057e5533f7ca0a09e28d92e3fa2f5d429059e6/docs/batch1/第一批研发与验收记录.md)、[统一总纲](https://github.com/yuliyaprotas493-boop/zhan/blob/e12c078b413933845f2184e72abe654e821a6a87/docs/下一代统一架构与开发总纲.md)第 3、7 节及本工位相关总纲。历史实现先核实再复用。目标是同一真实目标可追溯、可恢复、可验收。
- 独占写入范围为 backend/stage_e/{authority,d_authority,d_receipts,evidence_progress}.py、backend/stage_g/{artifacts,registry}.py、backend/verification/。保持 tree_hashes 及既有导出兼容。 另可在自有 Python 模块测试目录新增文件名含 batch2_d 的专用测试。 其余只读。已有越界编辑先隔离差异，交总集成者裁决，不覆盖他人工作。

## 施工任务

从原文、历次修订、条款、工作单元、产物到工具回执建最小引用关系。复用 artifacts 与 registry。候选按确切版本与完整清单核对，检测未覆盖、删除、变更、旧结论和缺证。只复核受影响项，无法证明无关时扩大复核。

实现 verification.port.evaluate。核实 C 的历史覆盖与 E 的最终全读结果，真实身份、家族、产物摘要和审核材料必须对应同一候选。施工者换名、换实例不能自审。机器、独审、可交付、用户签收四项分列。给出条款级原因、所缺证据及有界返工建议，不自行重派。

本端口 `verification.port`，操作为 evaluate。实现 build_port(*, root, deps) 与 handle(message)，用 ports.json 的本工位样例做格式对照，不要把样例硬编码为业务结果。

## 准入与交回

缺产物、无原件、旧审查、变更候选、修订条款、参与过施工、同家族冒充、材料截断、缺独审、缺用户签收分别测试。完整合格样本必须可交付，未签收保持 pending，重复判定不启动交付。提供判定矩阵。合成回执不得当作真实跨家族终审。

只用临时目录、隔离账本、本地测试数据。禁止动 UI、生产数据、密钥、真实付费服务、部署、合并主线或强推。不得降低隔离、修改原断言换通过。单个新增源码文件遵守仓库行数和体积门槛。公共 HTTP、前端、跨域接线、冲突裁决由总集成者完成。

仅提交自己的分支，有授权与写权限时推送该分支，否则交付从固定基线导出的 git format-patch。交回分支名、完整基线与最终 SHA、文件清单、契约版本、依赖及接线点、测试命令和实测、失败与未测、切回步骤。无须等待常规决定。未接通和测试替身须标明。

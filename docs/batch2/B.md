# B · 算力经济与预算

**保留已经完成的工作，继续原工位。** 先读同目录 [CONTRACT.md](CONTRACT.md) 和 [ports.json](ports.json)。这是公共接口补充指令，不要求重建、清空或变基。原私有实现优先加薄适配。立即开始真实源码开发与测试，不等待别路。

## 基线与工作区

- 仓库 https://github.com/yuliyaprotas493-boop/zhan ，研发基线 dev/zhan-unified-batch1-e12c078 的 `0f057e5533f7ca0a09e28d92e3fa2f5d429059e6`。唯一施工分支 `dev/batch2-b-budget`。检查 git status -sb、git log -3 --oneline、git merge-base --is-ancestor 0f057e5533f7ca0a09e28d92e3fa2f5d429059e6 HEAD。已有分支先核对祖先、未提交修改与远端差异；新开工从固定提交创建。基线不符保留工作，在独立工作区处理并报告。不得从文档分支施工或合入文档分支。
- 阅读基线 AGENTS.md、[第一批记录](https://github.com/yuliyaprotas493-boop/zhan/blob/0f057e5533f7ca0a09e28d92e3fa2f5d429059e6/docs/batch1/第一批研发与验收记录.md)、[统一总纲](https://github.com/yuliyaprotas493-boop/zhan/blob/e12c078b413933845f2184e72abe654e821a6a87/docs/下一代统一架构与开发总纲.md)第 3、7 节及本工位相关总纲。历史实现先核实再复用。目标是同一真实目标可追溯、可恢复、可验收。
- 独占写入范围为 backend/miniswe_adapter/{budget_ledger,budget_proxy}.py、backend/stage_g/budget.py、backend/orca/{spend_account,model_resources,budget_bridge}.py 及 backend/orca/batch2_b_*.py。已有其他预算文件若已按旧单修改，保留并单列差异，不再扩大写入。 另可在自有 Python 模块测试目录新增文件名含 batch2_b 的专用测试。 其余只读。已有越界编辑先隔离差异，交总集成者裁决，不覆盖他人工作。

## 施工任务

从 BudgetLedger.reserve/settle/recover、UnifiedBudget 的 seat cap、Orca 实际发送和 spend_account 追踪同一笔消耗。按池和单位画出谁预留、谁结算、谁只读。Orca 管启用的金额/信用，代理管 Token，资源槽管并发，不重复扣账。

实现 orca.budget_bridge 的六个操作。稳定调用号关联原始供应商回执，原子争用、独立子额度和共享父限额同时成立。保护施工、独审、返工额度。未知保留，迟到可结算，冲突隔离。硬限无可靠上界拒发。按目标分阶段汇总实际与未决，等待时长与货币分列。复用 SQLite 和现有 Rust，保留旧账本读取。

本端口 `orca.budget_bridge`，操作为 reserve、mark_sending、settle、hold、release、lookup。实现 build_port(*, root, deps) 与 handle(message)，用 ports.json 的本工位样例做格式对照，不要把样例硬编码为业务结果。

## 准入与交回

用临时库及本地接收端，在预留、可能发送、收到回执、结算后分别终止并重启。覆盖并发抢占、重复 mark_sending、同号改内容、回执冲突、取消竞态、迟到回执、未知金额、审核余额和旧库恢复。逐案列初始额、已结、占用、未决、可用与实际发送次数。交回迁移和退回说明。

只用临时目录、隔离账本、本地测试数据。禁止动 UI、生产数据、密钥、真实付费服务、部署、合并主线或强推。不得降低隔离、修改原断言换通过。单个新增源码文件遵守仓库行数和体积门槛。公共 HTTP、前端、跨域接线、冲突裁决由总集成者完成。

仅提交自己的分支，有授权与写权限时推送该分支，否则交付从固定基线导出的 git format-patch。交回分支名、完整基线与最终 SHA、文件清单、契约版本、依赖及接线点、测试命令和实测、失败与未测、切回步骤。无须等待常规决定。未接通和测试替身须标明。

# A · 统一执行与动态组织

**保留已经完成的工作，继续原工位。** 先读同目录 [CONTRACT.md](CONTRACT.md) 和 [ports.json](ports.json)。这是公共接口补充指令，不要求重建、清空或变基。原私有实现优先加薄适配。立即开始真实源码开发与测试，不等待别路。

## 基线与工作区

- 仓库 https://github.com/yuliyaprotas493-boop/zhan ，研发基线 dev/zhan-unified-batch1-e12c078 的 `0f057e5533f7ca0a09e28d92e3fa2f5d429059e6`。唯一施工分支 `dev/batch2-a-execution`。检查 git status -sb、git log -3 --oneline、git merge-base --is-ancestor 0f057e5533f7ca0a09e28d92e3fa2f5d429059e6 HEAD。已有分支先核对祖先、未提交修改与远端差异；新开工从固定提交创建。基线不符保留工作，在独立工作区处理并报告。不得从文档分支施工或合入文档分支。
- 阅读基线 AGENTS.md、[第一批记录](https://github.com/yuliyaprotas493-boop/zhan/blob/0f057e5533f7ca0a09e28d92e3fa2f5d429059e6/docs/batch1/第一批研发与验收记录.md)、[统一总纲](https://github.com/yuliyaprotas493-boop/zhan/blob/e12c078b413933845f2184e72abe654e821a6a87/docs/下一代统一架构与开发总纲.md)第 3、7 节及本工位相关总纲。历史实现先核实再复用。目标是同一真实目标可追溯、可恢复、可验收。
- 独占写入范围为 backend/stage_e/{orchestrator,station_plan,org_bridge}.py、backend/stage_g/{org_runner,org_planner,dispatch}.py 另可在自有 Python 模块测试目录新增文件名含 batch2_a 的专用测试。 其余只读。已有越界编辑先隔离差异，交总集成者裁决，不覆盖他人工作。

## 施工任务

从 Workbench.advance、run_unit、OrgRun._admit_genorg/_run_plan 和 request_identity.invoke_bound 追踪。给单元建立稳定尝试与调用映射，复用 GenOrg 接纳、占用、释放和原有请求去重。E 推进目标，G 只接受单元。简单任务单人，复杂任务按依赖、能力、冲突和可用额度组织。

实现 stage_e.org_bridge。按契约注入 B/C/D/E/F，先以本地记录型替身驱动，保留旧入口。dispatch 对同一调用只允许一个外发者。每个并行工位有独立目录、资源预留、写集和回收机制，由唯一集成者收取增量。禁止在共享候选目录或全局 seat cap 上直接开线程。取消、阻断、失败依赖和返工设上限。

本端口 `stage_e.org_bridge`，操作为 dispatch。实现 build_port(*, root, deps) 与 handle(message)，用 ports.json 的本工位样例做格式对照，不要把样例硬编码为业务结果。

## 准入与交回

记录单人成功、两个独立单元实际重叠、同文件冲突、依赖失败、无任命、waiting、占用过期、额度拒绝、取消回收、断线重启和旧目标可读。未准入时接收端计数必须为零，未知后无第二次效果。区分分配、接纳、首个真实动作和交付。交回从 Workbench 到各端口的调用顺序及生产挂载点。

只用临时目录、隔离账本、本地测试数据。禁止动 UI、生产数据、密钥、真实付费服务、部署、合并主线或强推。不得降低隔离、修改原断言换通过。单个新增源码文件遵守仓库行数和体积门槛。公共 HTTP、前端、跨域接线、冲突裁决由总集成者完成。

仅提交自己的分支，有授权与写权限时推送该分支，否则交付从固定基线导出的 git format-patch。交回分支名、完整基线与最终 SHA、文件清单、契约版本、依赖及接线点、测试命令和实测、失败与未测、切回步骤。无须等待常规决定。未接通和测试替身须标明。

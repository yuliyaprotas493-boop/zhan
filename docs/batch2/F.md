# F · 组织记忆与上下文隔离

**保留已经完成的工作，继续原工位。** 先读同目录 [CONTRACT.md](CONTRACT.md) 和 [ports.json](ports.json)。这是公共接口补充指令，不要求重建、清空或变基。原私有实现优先加薄适配。立即开始真实源码开发与测试，不等待别路。

## 基线与工作区

- 仓库 https://github.com/yuliyaprotas493-boop/zhan ，研发基线 dev/zhan-unified-batch1-e12c078 的 `0f057e5533f7ca0a09e28d92e3fa2f5d429059e6`。唯一施工分支 `dev/batch2-f-memory`。检查 git status -sb、git log -3 --oneline、git merge-base --is-ancestor 0f057e5533f7ca0a09e28d92e3fa2f5d429059e6 HEAD。已有分支先核对祖先、未提交修改与远端差异；新开工从固定提交创建。基线不符保留工作，在独立工作区处理并报告。不得从文档分支施工或合入文档分支。
- 阅读基线 AGENTS.md、[第一批记录](https://github.com/yuliyaprotas493-boop/zhan/blob/0f057e5533f7ca0a09e28d92e3fa2f5d429059e6/docs/batch1/第一批研发与验收记录.md)、[统一总纲](https://github.com/yuliyaprotas493-boop/zhan/blob/e12c078b413933845f2184e72abe654e821a6a87/docs/下一代统一架构与开发总纲.md)第 3、7 节及本工位相关总纲。历史实现先核实再复用。目标是同一真实目标可追溯、可恢复、可验收。
- 独占写入范围为 backend/orca/context_guard.py、backend/stage_e/session_reuse.py、backend/org_memory/、scripts/benchmark-batch2-f* 另可在自有 Python 模块测试目录新增文件名含 batch2_f 的专用测试。 其余只读。已有越界编辑先隔离差异，交总集成者裁决，不覆盖他人工作。

## 施工任务

先研究已有 Context Compiler、权限过滤、会话复用、项目材料与增量输入。个人、组织、项目、岗位、成员、临时任务材料分域。身份由 C 提供，授权由宿主确认。只维护材料及版本依据，复用已有存储，避免重型新服务。

实现 org_memory.port。先验身份、项目、用途、任命与权限版本，再检索、压缩、排序、缓存和组装。来源、版本、可信度、时效、冲突与撤回均可追溯。缓存按完整作用域隔离。撤回同步失效派生摘要、引用和旧缓存；模型推测与沉默不可晋升偏好。必要条款超限返回明确失败，不静默截掉。

本端口 `org_memory.port`，操作为 compile、validate、revoke。实现 build_port(*, root, deps) 与 handle(message)，用 ports.json 的本工位样例做格式对照，不要把样例硬编码为业务结果。

## 准入与交回

混合两个项目同名文件、私人与公共材料、正式与临时成员、调岗、更换模型、纠正、过期、撤回、旧缓存与跨用途访问。观察检索前候选及最终结果均无越权，合法关键材料仍在。对照现有增量模式，交回字符数、读量、耗时、RSS、缓存命中、必要材料覆盖率。无可靠计数器只报字符。重复消耗降低 90% 为挑战。

只用临时目录、隔离账本、本地测试数据。禁止动 UI、生产数据、密钥、真实付费服务、部署、合并主线或强推。不得降低隔离、修改原断言换通过。单个新增源码文件遵守仓库行数和体积门槛。公共 HTTP、前端、跨域接线、冲突裁决由总集成者完成。

仅提交自己的分支，有授权与写权限时推送该分支，否则交付从固定基线导出的 git format-patch。交回分支名、完整基线与最终 SHA、文件清单、契约版本、依赖及接线点、测试命令和实测、失败与未测、切回步骤。无须等待常规决定。未接通和测试替身须标明。

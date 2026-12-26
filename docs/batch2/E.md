# E · 性能与百倍挑战

**保留已经完成的工作，继续原工位。** 先读同目录 [CONTRACT.md](CONTRACT.md) 和 [ports.json](ports.json)。这是公共接口补充指令，不要求重建、清空或变基。原私有实现优先加薄适配。立即开始真实源码开发与测试，不等待别路。

## 基线与工作区

- 仓库 https://github.com/yuliyaprotas493-boop/zhan ，研发基线 dev/zhan-unified-batch1-e12c078 的 `0f057e5533f7ca0a09e28d92e3fa2f5d429059e6`。唯一施工分支 `dev/batch2-e-performance`。检查 git status -sb、git log -3 --oneline、git merge-base --is-ancestor 0f057e5533f7ca0a09e28d92e3fa2f5d429059e6 HEAD。已有分支先核对祖先、未提交修改与远端差异；新开工从固定提交创建。基线不符保留工作，在独立工作区处理并报告。不得从文档分支施工或合入文档分支。
- 阅读基线 AGENTS.md、[第一批记录](https://github.com/yuliyaprotas493-boop/zhan/blob/0f057e5533f7ca0a09e28d92e3fa2f5d429059e6/docs/batch1/第一批研发与验收记录.md)、[统一总纲](https://github.com/yuliyaprotas493-boop/zhan/blob/e12c078b413933845f2184e72abe654e821a6a87/docs/下一代统一架构与开发总纲.md)第 3、7 节及本工位相关总纲。历史实现先核实再复用。目标是同一真实目标可追溯、可恢复、可验收。
- 独占写入范围为 backend/stage_g/scan.py、scripts/benchmark-batch1.py、scripts/benchmark-batch2-e*、backend/performance/。三个 backend/{core-rust,runtime-rust,genkernel-rust} 仅新增性能专用模块与最小注册，不改公共协议和锁文件。 另可在自有 Python 模块测试目录新增文件名含 batch2_e 的专用测试。 其余只读。已有越界编辑先隔离差异，交总集成者裁决，不覆盖他人工作。

## 施工任务

复查 docs/batch1/scan-pairs.jsonl 和 CandidateScans。已有稀疏样本读量比 102.8×、耗时加速约 1.91×。分离遍历、stat、读、哈希、分配、序列化与进程通信。先消除重复工作，再比较 Python、Rust 批处理或复用进程。

实现 performance.port。旧全量、第一批和新实现必须同输入、同完整性。保留旧基准可重放，新增结果单列。独占可信副本才能局部复用，末尾独立全读；通知缺失、未声明修改、删除、缓存异常必须检测或回退。不能从声明写集推断实际变更。

本端口 `performance.port`，操作为 snapshot、verify。实现 build_port(*, root, deps) 与 handle(message)，用 ports.json 的本工位样例做格式对照，不要把样例硬编码为业务结果。

## 准入与交回

测冷/热、小/大目录、1/16/128 轮、稀疏/部分/全变更。按机器余量测 1/4/8/16/32/64 路本地负载，触及资源上限停止。留交替配对原始样本、分位算法、P50/P95/最大值、CPU、RSS、读取字节、属性查询、成功交付量和错误率。逐点等价，保留退化样本。未测的 4 核 8GB 与真实 Agent 吞吐不得推算成成绩。

只用临时目录、隔离账本、本地测试数据。禁止动 UI、生产数据、密钥、真实付费服务、部署、合并主线或强推。不得降低隔离、修改原断言换通过。单个新增源码文件遵守仓库行数和体积门槛。公共 HTTP、前端、跨域接线、冲突裁决由总集成者完成。

仅提交自己的分支，有授权与写权限时推送该分支，否则交付从固定基线导出的 git format-patch。交回分支名、完整基线与最终 SHA、文件清单、契约版本、依赖及接线点、测试命令和实测、失败与未测、切回步骤。无须等待常规决定。未接通和测试替身须标明。

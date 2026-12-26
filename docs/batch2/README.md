# 绽 · 第二批并行研发协调目录

先读 [公共契约 v1](CONTRACT.md) 与 [18 项操作字段表和样例](ports.json)，再读所在工位的任务书。协调分支只存文档。原研发基线固定为 0f057e5533f7ca0a09e28d92e3fa2f5d429059e6，保留在途成果。无需合并、重置或复制协调目录到施工分支。

| 任务书 | 施工分支 | 适配模块 |
|---|---|---|
| [A · 统一执行与动态组织](A.md) | `dev/batch2-a-execution` | stage_e.org_bridge |
| [B · 算力经济与预算](B.md) | `dev/batch2-b-budget` | orca.budget_bridge |
| [C · 固定成员与控制权交接](C.md) | `dev/batch2-c-members` | members.port |
| [D · 意图、证据与独立审查](D.md) | `dev/batch2-d-verification` | verification.port |
| [E · 性能与百倍挑战](E.md) | `dev/batch2-e-performance` | performance.port |
| [F · 组织记忆与上下文隔离](F.md) | `dev/batch2-f-memory` | org_memory.port |
| [G · 独立验收与环境复验](G.md) | `dev/batch2-g-acceptance` | 只测不施工 |

总集成者先验证各路基线、写入范围、端口往返和失败关闭，再在干净集成分支接入 B/C/F、E/D、A 与 V9 宿主。G 先独立冻结留出测试，后在集成候选 SHA 上终审。机器通过、独审和用户签收分开。任何缺口仅阻断对应新路径，保留历史核对。

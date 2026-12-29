# 《绽》V9 工单如何交给独立审查官

**优先补上普通源码工单从“已送审”到“独审方已接单”的一步。** 在本地提交 `3657e2a0`，施工员签署候选后，队列会核对原单、轮次与实际修改，生成试验请求并等回件（Z4–Z7）。普通项目的后台续办只获准收件，等候时会释放工作进程。自动启动两种程序仅限逐字修订，且按首轮指针唤醒（Z8–Z11）。因此，试验请求存在只证明送出，不能证明独审已经开始。

建议让**独审方**在另有明确审阅授权和可用额度时自动收件。每次唤醒都从原单重建本轮试验，核对委托、任期、候选和审查人。以原工单、委托摘要、轮次和试验摘要定位同一次审查，在独审端持久记录唯一认领。项目宿主只收证据，不能持独审密钥或借续办授权调用模型。没有授权或审查程序不可用时，在原单显示谁要接手、为何尚未开审。

## 四组可核验的取舍

| 项目 | 源码与上游测试断言 | 《绽》采用边界 |
|---|---|---|
| Paperclip | [移交](https://github.com/paperclipai/paperclip/blob/526a413d6ca61f56025f85b58f002019e3c23846/server/src/services/issue-execution-policy.ts#L1057-L1116)保留退回对象。[施工报完工](https://github.com/paperclipai/paperclip/blob/526a413d6ca61f56025f85b58f002019e3c23846/server/src/__tests__/issue-execution-policy.test.ts#L214-L238)后是 QA 待审且决定为空。[同阶段重提](https://github.com/paperclipai/paperclip/blob/526a413d6ca61f56025f85b58f002019e3c23846/server/src/__tests__/issue-execution-policy.test.ts#L2411-L2475)后旧尝试号报错。 | [尝试号可选](https://github.com/paperclipai/paperclip/blob/526a413d6ca61f56025f85b58f002019e3c23846/server/src/services/issue-execution-policy.ts#L664-L711)，[只有本人可审时可以跳过](https://github.com/paperclipai/paperclip/blob/526a413d6ca61f56025f85b58f002019e3c23846/server/src/__tests__/issue-execution-policy.test.ts#L1227-L1261)。这里每轮都核对试验摘要，缺独立人选就停。 |
| edict（三省六部） | [先记派给谁](https://github.com/cft0808/edict/blob/14a207557719c046af0f993a7bff1cc5a5015b33/dashboard/server.py#L2114-L2132)，启动时[重扫排队项](https://github.com/cft0808/edict/blob/14a207557719c046af0f993a7bff1cc5a5015b33/dashboard/server.py#L1393-L1412)。[缺程序](https://github.com/cft0808/edict/blob/14a207557719c046af0f993a7bff1cc5a5015b33/dashboard/server.py#L2200-L2214)时，[测试](https://github.com/cft0808/edict/blob/14a207557719c046af0f993a7bff1cc5a5015b33/tests/test_dashboard_dispatch.py#L29-L59)要求状态、错误和流转日志均可查。 | 可重扫，不能仅凭排队字段重发。认领后中断须先核实原回执。 |
| OpenAI Agents SDK | [恢复执行者](https://github.com/openai/openai-agents-python/blob/7869eec5144ce9a9bdb96013473a008aa57c7e45/src/agents/run_state.py#L5126-L5149)时[检查显式身份](https://github.com/openai/openai-agents-python/blob/7869eec5144ce9a9bdb96013473a008aa57c7e45/src/agents/run_state.py#L4350-L4382)。[同名角色换序](https://github.com/openai/openai-agents-python/blob/7869eec5144ce9a9bdb96013473a008aa57c7e45/tests/test_run_state_agent_identity.py#L306-L335)仍找到原人，[删去原人](https://github.com/openai/openai-agents-python/blob/7869eec5144ce9a9bdb96013473a008aa57c7e45/tests/test_run_state_agent_identity.py#L500-L513)后恢复报错。 | 无显式身份时仍有名称回退，[同名签名含模型配置](https://github.com/openai/openai-agents-python/blob/7869eec5144ce9a9bdb96013473a008aa57c7e45/src/agents/_run_state_agent_identity.py#L450-L461)。七席按成员编号和任命记录核权，名称、模型均不能授予席位。 |
| CrewAI | [临时委派](https://github.com/crewAIInc/crewAI/blob/7122963e4f05905a6c9581f8669830f362b4c5a6/lib/crewai/src/crewai/crew.py#L1875-L1887)点名后，[测试](https://github.com/crewAIInc/crewAI/blob/7122963e4f05905a6c9581f8669830f362b4c5a6/lib/crewai/tests/test_crew.py#L397-L442)中两种工具都只列研究员。[临时模型映射](https://github.com/crewAIInc/crewAI/blob/7122963e4f05905a6c9581f8669830f362b4c5a6/lib/crewai/src/crewai/llm_overlay.py#L127-L169)退出或异常会[恢复原设置](https://github.com/crewAIInc/crewAI/blob/7122963e4f05905a6c9581f8669830f362b4c5a6/lib/crewai/tests/test_llm_overlay.py#L65-L94)。 | [未点名可能面向全组](https://github.com/crewAIInc/crewAI/blob/7122963e4f05905a6c9581f8669830f362b4c5a6/lib/crewai/tests/test_crew.py#L446-L475)。临时人员要明确列入本单，结算后释放。新委托可换适配器，[跨服务不沿用凭据](https://github.com/crewAIInc/crewAI/blob/7122963e4f05905a6c9581f8669830f362b4c5a6/lib/crewai/tests/test_llm_overlay.py#L391-L405)，旧审件仍按原身份与来源核验。 |

七个常任席位保持不变。建议个人决策大脑守住本人意图，总架构师定验收范围，执行总管跟踪交接，首席工程师负责候选，资源总管核额度，知识总管存证，独立审查官决定通过或退回。临时施工员只领本单任务，不能自行验收。七席不等于七次模型调用。现有本机 Qwen 路径限定作者及独审来源，模型替换须先满足该约束（Z1–Z3、Z14）。

## 建议验收

用合成工单和记录次数的替身做下列检查，不接付费模型。

1. 关掉页面，签署候选后在认领前重启，同时送两次唤醒。独审方有授权时原单只出现一次认领，工单余量不变。仅有续办授权时，认领和调用均为零。
2. 认领后中断，再启动两次。待回执与原审方确认的结果未知分开显示。两者均无新增调用、扣费、签署或交付。用量未知不填零。原件已签却缺证据时继续等待，补齐匹配证据后只推进一次（Z12–Z13、Z17、Z19）。
3. 同一人卸任再任，旧委托的接单和回件都不能推进。临时人员结算后不能用原任务权限领取下一单。切换模型不改变成员编号，也不能重写已签请求（Z2–Z3、Z14、Z16、Z22）。
4. 首轮退回后原单进入第二轮，旧稿或迟到的首轮决定无效。第二次退回不建第三轮。通过时按原目标进入隔离副本，再核实文件回执。原想法入口仍只打开同一张工单，系统不替本人验收（Z15、Z18、Z20–Z21、Z23–Z24）。

**取证范围**　仅静态读取固定提交，未运行上游或本地测试。以上验收是建议。行号、Git 对象摘要与访问时间见 [references.json](references.json)。

**商业使用**　[Paperclip](https://github.com/paperclipai/paperclip/blob/526a413d6ca61f56025f85b58f002019e3c23846/LICENSE#L1-L21)、[edict](https://github.com/cft0808/edict/blob/14a207557719c046af0f993a7bff1cc5a5015b33/LICENSE#L1-L21)、[OpenAI Agents SDK](https://github.com/openai/openai-agents-python/blob/7869eec5144ce9a9bdb96013473a008aa57c7e45/LICENSE#L1-L21)、[CrewAI](https://github.com/crewAIInc/crewAI/blob/7122963e4f05905a6c9581f8669830f362b4c5a6/LICENSE#L1-L19) 的根许可均为 MIT 条款，允许商用。复制软件或实质部分时须保留版权与许可声明。模型、外部服务及依赖另核条款。本文只比较行为，未移入外部实现。

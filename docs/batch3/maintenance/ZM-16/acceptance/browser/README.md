# ZM-16 个人空间独验材料

先读 freeze.md。原版看 baseline/last.png，候选看 candidate/last-only.png。两轮三张隔离测试工单、原文与样件输入一致。甲两单分别签收和退回后，只剩乙有可核对回件。原版「已交办（2）」中仍要逐条找，候选筛选留下乙一条。分步现场与测试边界见两目录内 readme.md。

- events.jsonl 按运行先后摘取原始交互记录。保留测试目标号、可见文本、步骤前后工单与签收复用状态、复核摘要和网络动作，不含启动地址、访问令牌、角色身份及用户目录。digests 为单张工单五份核对文件摘要映射按 Python json.dumps 排序键默认格式再计算 SHA-256。主动签收会重做核验，用户决定和目录查找分开比对。
- summary.json 提供明文样件及输入摘要、现场聚焦目标、试用副本及已离线验签的独审包摘要、完整步骤核查结果、首次及末次五份文件摘要。原版显式签收后发生一次测试断言中止，说明见 baseline/readme.md，因此以 accept0-before 和下一次 mixed-before 交叉核准。会话结束仅对正常完成的脚本输出。不同轮次公钥、证据、编号应不同，试用副本摘要应逐一相同。
- scripts 是实测脚本快照，供审计阅读。原版录入首条想法和首次开项时两次调整入口选择器，早期临时脚本未单存，运行摘要和测量记录保留。原版 round1 从 first 至 openmobile1，round2 从 recent 至 accept0，round3 从 mixed 至 withdraw。候选 round1 顺序为 save012 issue0 issue1 issue2 browse browsemobile partial open0 openmobile1 recent privacy accept0 mixed return1 last withdraw。round2 增补 loading。输入正文在脚本的 phrases 和 source 中。脚本复用了原仓库 scripts 内的 test_zhan_project_switch、test_zhan_text_lifecycle 等，依赖 Python Playwright、Chromium 与安装包。本次 launch 只连接环回地址，默认 liveDispatch=false，未调用模型。记录和图片可离线核对，无需执行测试脚本。
- 仅在本包离线复算时，进入本目录执行 sha256sum -c SHA256SUMS。对同名步骤前后比对 events.jsonl 的 ledger，并对照 summary.json 的 checks、before、after、opened 和 verifiedCopies。本包不含真实工单、生产资料或测试用户的原始目录。

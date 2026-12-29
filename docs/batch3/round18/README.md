# 第十八轮 · 从交付到自己的判断

成本核对只回答给定材料能回答的问题。V9 的“按 6 个月讨论怎么选”把使用期、各项金额、排名、预算、依据及版本带入本人讨论。用户可以记录理由、反馈，重新考虑并返回原报告。记录不会购买、派单、签收，未核实的反馈不升级成组织事实。

- 0b4ed66 从仍有权限的已交付报告和当前输入复核回执、独审、预算、摘要。ba46d99 用同一份私人账本按交付版本和月份隔离，重复打开回到原题。70ced64 接入 V9。历史快照只描述选择时看到的资料。
- 2ae2e71 在核验冲突时最多等候 250 毫秒取共享读锁，不自动重派任务。独立审查工位使用独立演练，修复前有效读取 116/120，修复后 120/120。24 次替换报价均被拒绝，见[独审记录](../round18-audit/README.md)。
- 浏览器重开四次，试算 6、3、12、6 个月。6 个月时租用和购入都为 3,100 元。测试人在演练中选租用，给出按月退出的理由，再明确反馈无法按月退出。修复后追问解约与退款，历史理由仍在，另外两题未继承选择。见[改前](evidence/before-feedback.png)、[反馈后](evidence/390-feedback.png)、[来源](evidence/320-source.png)、[文字导出](evidence/personal.txt)。这些是测试输入。
- 证据来自 [R17](../round17/README.md) 的真实本机任务 g-121a0e3192。5 条回执、9 份请求与对应签名及原任务信息逐字节不变。未替所有者签收。限定本机规则推断，未运行模型或核查市场报价。
- [浏览器记录](evidence/browser.log)和[重启复测](evidence/restart.log)来自 Chromium 156。2ae2e71 的 Linux 试用包 SHA-256 为 f5cfc02f48f48a432c0031fb762983386333adfa576d3c453656b35ffd3782c3。[选定回归](evidence/regression.log)共 290 项 Python 测试，另计前端计算、报价文件和离线归档各项核对。不是全仓或多日稳定性结论。

仓库根目录设置 PYTHONPATH=backend 与 CONSOLE_CORE_BIN 指向本地编译的 console-core，关闭模型付费及路由。执行 bash docs/batch3/round18/regression.sh "$NEW_TEST_DIR"。浏览器脚本 decision.py 的参数依次为专用演练目录、输出目录。脚本只接受已独立签署、未代签收的原 R17 现场，普通克隆不包含私人数据库、凭据和私钥。公开核对可先运行 python docs/batch3/round17/verify.py，另见[试算](../round18-editor/README.md)及[独立证据读取](../round18-proof/README.md)。

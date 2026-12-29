# 第十七轮 · 从一句请求到可核对的报价比较

## 在本人电脑上试用

下载本机包，用独立的空目录解压。在 zhan-local 内用 `python3 start.py --compare-costs --data "$HOME/.local/share/zhan-cost-trial" --browser` 新建演练。在 V9 输入“请帮我比较这几种方案的总成本”。再次启动只需同一个 --data 和 --browser。默认没有独审签署人，现场会保留在待审。已经完整复核的例子可直接看[三种期限](evidence/browser/390-tie.png)、[超预算依据](evidence/browser/320-source.png)和[原始交付](evidence/browser/COSTS.json)。自选材料、环境及审查员要求见[试用说明](../round12-kit/README.md)。

把选择期限和约束交给本人。没有购买、咨询商家或外部研究。本例用的是本地演练报价。控制台中的“成本”是组织执行开销，报告中的“总价”是报价假设，两者独立。

## 代码和验收

- 总架构与集成 354ed6f、ea17302、ae1f718 将一次性、每月和退出费用按人民币分核算，按交点和越过预算的月份切分，保留整月并列、零费与超支。主流程沿用任务认领、预算、任命和审核。成本模式独占一个授权，不能追加给旧工作区。
- 独立复算实现 be75944 逐月用 Decimal 校验原始材料和全部输出字节。[边界及随机对照](../round17-check/README.md)与本轮 500 组交点测试分别记录。[封装与重启](../round17-kit/README.md) 5076f13，[独立 HTTP 复核](../round17-audit/README.md) 56539d0、2ba6781。独审人和施工者隔离，模型同属 GPT-6。签名属本机演练，无跨家族结论。
- [实际 Chromium](evidence/browser.log) 390 宽，点击至接单 141.04 毫秒，仅单例。关页时 0 回执，服务继续运行。4 个文件接着 1 个汇总，5 笔全结算，4 份初审、1 份汇总复审、4 份人员更新后的重核共 9 份签名。零模型调用，零付费，未代用户签收。3 至 5 月租用最低，6 月租用和购入同为 3100 元，7 至 12 月购入最低。12 月购入比租用少 2400 元。租用第 10 月起超出 5000 元，定制始终超支。
- [首次核验](evidence/first-report.json) 任务通过，完整性失败。解压包无 Git。b2d7d5e 仅为从隔离入口启动的试用包加入完整文件边界，启动时绑定清单、版本与路径信息，核验前后读取所有文件并核对摘要。源码版本仍须核验 Git。初始包升级后[核验通过](evidence/verification-report.json)，24 个受控文件对照未变化。交付附 23 个原始文件和任务元数据摘要，完整私人目录不外发。[独立复测](../round17-boundary/README.md) 检查另一份真实订单，两轮各 5 种变化均未放出交付。遇到变更，应重新解压可信包并重启，不能复用旧结论。清单核对依赖初次取得可信发行包。
- [离线首次复算](evidence/before-close.json) 被组织库的空 WAL 与共享内存文件挡住。确认停服、无待写帧，在服务锁内使用 SQLite 正常打开检查再关闭。未手删日志，主文件[摘要相同](evidence/close.log)。[二次复算](evidence/packet.json)与独审工具输出逐字节一致。
- c724a3a 补充命令的 wait4 峰值，按 PID 回收并限制 stdout/stderr 尾部。原[资源上限用例失败](evidence/first-continuity.log)。用 [probe.py](probe.py) 分别在 b2d7d5e 与修复后对同一条极短 Python 命令连续采 36 次。[先](evidence/r17-before.jsonl)后[两组](evidence/r17-after.jsonl)峰值为零 33→0，中位墙钟 19→22 毫秒，耗时增加约 16%。旧全局子进程峰值不再跨命令串用。多进程同时峰值仍受采样误差影响。此改动不代表 Rust 单元性能变化。
- 二次升级至 c724a3a 后[自动核验](evidence/upgrade-report.json)检查了 138 项，当前包压缩文件 2211582 字节，SHA-256 为 e404414bc242c22d6db6e41b3eed4cc02d5ce74c364855ae17789da1f5c0d02d。[三种宽度](evidence/upgrade-browser.log)重开同一任务，检查切换期限、并列、报价来源、退出和下载。交付 1126 字节，下载与已签文件相同。订单与签名来自 ae1f718，未在升级时重做。

## 复验与回退

在仓库根目录设 PYTHONPATH 为 backend，准备 Python、cryptography、Chromium、Playwright、项目依赖和三个本地 Rust 发行程序。执行 `python docs/batch3/round17/verify.py` 可核对冻结样例。执行 `bash docs/batch3/round17/regression.sh 新的私有目录` 复跑选定链路。[本次选定回归](evidence/regression.log)通过 274 项，另有浏览器和冻结样例检查。未全仓执行。重新签署需要独立审查员自主管理身份和逐项裁决，browser.py 不会签字。

回退时停服并保留数据目录，原文件任务可用第十六轮原包。成本工作区需要支持新合同的版本，禁止降级为文件清单或重发订单。下一步在私有讨论里引用核验过的成本，同时解释价格之外还缺哪些证据。选择和签收依然分离。

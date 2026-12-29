# 第 20 轮 · 从本人试算到组织交付

用第十九轮单文件工具调整四份报价和预算，导出本人草稿，再作为全新项目的演练材料。前一版在只检查完材料时就可能说“核对已完成”，成员履历也把不同工作统一写成校验文件。本轮在 36786e5、b28789c、023d38c、3cecc53 分别纠正归属、授权内进度、移动端呈现和预算来源。

Chromium 156 实测点击到接单 159.62 毫秒，单次记录。关页时零回执。服务继续处理，四位本地成员检查五份输入，一位汇总。六笔结算无模型和支付费用。独立实例先固定预期，核对后分三次签署 5、1、5 件，汇总的 1157 字节与预期逐字一致。保留用户签收。独审记录见 [172327f](../round20-audit/README.md)，同家族隔离，未做跨家族放行。未签项目仍停在独审。

- [浏览器驱动](browser.py)、[记录](evidence/browser.log)、[重开旧版与未签项目](evidence/upgrade.log)、[封存输入](evidence/input)、[现场](evidence/browser)、[凭据](evidence/packet.json)。
- `python -B docs/batch3/round20-audit/compare_packet.py docs/batch3/round20/evidence/packet.json` 可再次比对。
- 在 172327f 隔离检出执行 [regression.sh](regression.sh)，[296 项选定回归通过](evidence/regression.log)。活动检出曾出现[重启测试单次失败](evidence/earlier-failure.log)，单组 11 项重跑及上述完整隔离重跑通过，原因未确定。未放宽判定。

本轮未测系统提速。可在原授权目录按对应签署包版本重开。通用愿望仍需本人补全方案，下一步用家庭机器人公司这一实际愿望检验能否自行交出第一份有依据的研究成果。

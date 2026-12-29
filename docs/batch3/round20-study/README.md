# 第二十轮 · 关页后，谁在等谁

[实测字段](result.json)来自解包版 `2ae2e71`，Chromium 156，390 × 844 触屏视口。自造五份报价、一份预算，未配置签署人。只访问新建的私有演练。以下问题是修复前的观察。

## 用户最容易误会的三处

1. **任务首页说「核对已完成」，但没有比较结果。** 提交时是执行中，关页时零回执。服务保持运行，页面全部关闭后进入待审。重开见六份文件校验成功、六项待审、汇总未执行。无签名时没有下载或签收入口。建议写「6 份文件已校验，待独审，尚未比较总成本」，直接露出详情中「本次演练没有独立签署人」的说明。此处的费用 0 是本机执行费用，与 3,200 元方案预算分开。
2. **从成本任务点进核验员，档案却写「生成项目文件校验清单」。** 同一目标的四名成员都显示「逐份计算文件摘要以生成校验清单」。建议由已授权计划区分清单、查重、交接和成本比较，按实际单元说明分工，不把分派当成交付。
3. **有「独立审查官」这个席位，仍然无人能签。** 此案七项职能均未任命，十四名候选及五名本地成员另列。实际四名核验员分别提交 2、2、1、1 份回执，汇总负责人尚无回执。成员名册可旁注「本项目实际提交回执 4 人」。签署条件要从项目授权判断，不能从任职推断。

## 可复用的事实

下列端点同属 `/api/stage-e`。独审通过后的分支仅核对源码，未对本案执行。

- `GET /workspaces` 的 `remainingObjectives` 为空表示本次订单已用。`GET /workspaces/{id}` 取 `status`、`kernel.units`、`projectDelivery.participants`。执行中不要把初始 `verdictLabel` 的「未通过」读成失败。`executionFacts.pending` 还包含执行中或待核对单元，仅在明确待审阶段描述待审量。
- `GET /directory` 的 `seats`、`bots`、`operators` 分组来自登记库。`GET /members/{id}` 的 `current/history` 由任命、项目回执与结算关联，未知步数保留空值。
- 本案 `GET /workspaces/{id}/verify` 为 `PENDING`。结合 `trialNoSigner`、`attention`、`checkFailed`、`releaseChanged` 解释停留原因。只在 `projectDelivery.verified && !accepted` 且交付存在时提示查看及签收，继续区分演练与正式记录。
- `GET /deliberations` 本案为空。已核验报告可由 `POST /deliberations/from-costs` 传目标、胶囊和月份独立复算。选择和实际反馈查讨论详情。反馈标为本人报告、`verified=false`，修改方向或收到反例时需重新判断。讨论不会自动产生签收、执行或跨话题提醒授权。

## 重跑原版

```sh
python3 -B docs/batch3/round20-study/probe.py /path/to/zhan-r18-linux.zip
```

探针限定原包摘要，使用现有 Playwright、系统 Chromium、unzip 和回环端口。一次性连接仅在内存中使用。只发连接、意图预览、建单三个 POST，其余为同源读取。服务退出后清理临时目录。成员数量、关页时已完成的工作量可能随机器变化。

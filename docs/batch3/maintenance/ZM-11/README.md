# ZM-11　不用先知道姓名也能按职责找人

**未交付，独审结果未知。** 首轮试件进入独审后，独审方实际启动了一次离线引擎。命令于 2026-12-29 02:41:18 UTC 异常退出。只存在已接件和占用记录，没有原始答复、计量、封存结论或签写回执。[独审方原始记录与时间核对](review/attempt-56d8ab23/README.md)写明其持续时间接近内部时限，通用错误不足以确定唯一原因。不得重发、换名加审、代签或把未知用量记作零。

集成负责人停下原前台服务，使用原安装包在 390 像素宽 Chromium 从个人原话[回到原工单](review/after-unknown/04-task.png)。[核对前后](review/after-unknown/result.json)都只有一单，55 份源码副本及原文件哈希相同，剩余 0 单，不能下载、签收或复用。页面仍然只提示等待独审，需要能区分已经退出且没有原始答复的情况。核对材料的 [SHA-256](review/after-unknown/SHA256SUMS) 可在该目录复查。

名册施工提交 `9ea2f266` 留在独立研发分支。ZM-12 和 ZM-13 的后续交付线从 ZM-10 的集成版本重建。以 `git diff --exit-code 628a07ac 5e6f8ae6 -- src/stage-e-genui/v9/{MemberDirectory.tsx,membersClient.ts,styles/members.css}` 可验证名册三个文件均保持旧版。

这是《绽》维护团队从上一个使用说明工单提出的真实软件问题。没有把维护者的提议记成产品所有人的亲自签收。先看[原话](acceptance/wish.txt)、[冻结判据](acceptance/criteria.md)和[原版实测](acceptance/README.md)。

## 从个人空间交办源码

- 基线 `628a07ac`。390 × 844 的 Chromium 个人空间保存要求并只讨论。首次脚本误把个人页只读进度查询计入主动选择工程的读取，[首次退出](intake/first/zm11-intake1.log)时项目和工单均无。旧的切换脚本[原样复现](intake/z11-switch-before.log)，`29bf2b87` 分开核对同源进度查询和用户选择的来源，要求开项前收到的进度为空。[隔离测试复跑](intake/z11-switch-1.log)交回、核对、重开与下载均通过。
- 在同一份个人数据上冷启动，用原想法选 V9 的 55 份源码副本，核对[授权清单](intake/zm11-before.json)与[两方公开身份](intake/opened/04-members.png)。点开项后仍为 0 单。重新选原话、核对后只发一次，[正式记录](intake/opened/sent.json)的 `g-e7a4f818bd` 从点交办到收到响应 1295 毫秒，未计开项和选择。总上限 1 单，每版最多改 4 份。主工作台无外部派发。两位岗位各自保管私有身份。
- 工程作者 `author-gpt-maintenance` 以 GPT 家族真实领件和提交，工单摘要 `fe139fac1524c0253c9c36246a2b253af8f71936638bb175af94ae0ca7bfbdf2`。工程提交 `9ea2f266` 只改名册、筛选逻辑和名册样式，未改成员资料、任命和派工。集成构建核对 Rust 可执行文件、TypeScript、Vite 和[安装包](trial-56d8ab23/zhan-project-9ea2f266.sha256)，编译器保留单个脚本大于 500 kB 的提示。
- 从[个人原话](trial-56d8ab23/02-idea.png)进原工程，自动定位原单，剩余 0 单，首轮[试件](trial-56d8ab23/result.json)摘要 `56d8ab23a120bd7640a617c2fabe6e3d28964644c9f99f068ce9e9c9e09da16c`。[独审方从同版原件复原](review/static-56d8ab23.md)，55 份输出与候选提交相同。[独立 Chromium 验收](acceptance/candidate-9ea2f266/README.md)的桌面和窄屏各检查 26 行与 13 次档案往返，6 个职责词从全部未命中变为逐项正确。窄屏需纵向滚动。
- 离线审查程序 `audit-qwen3-maintenance` 独立于工程作者。用[预检记录](review/plan-56d8ab23/)核对同一候选、测试材料与上限。待真实结论、剩余步骤和交付核账完成后才能称为交付。用户尚未签收。回退时保留工单数据、授权和原件，切换为原程序，不能把退回或切换版本当作重新取得额度。

使用中发现从个人原话只能看到「已交办」，[工程内的真实状态](intake/waiting/result.json)却已精确到等待的岗位和轮次。后续 ZM-12 从此处继续。

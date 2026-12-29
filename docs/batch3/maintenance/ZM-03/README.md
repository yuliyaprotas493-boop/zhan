# ZM-03　没有工程资料也能开始使用

## 初次使用的阻塞

24f9fc39 用户只有应用包时，用新目录打开浏览器或获取本机一次性链接均退出 1。没有源码、工程作者、独审身份就不能记录个人想法，也看不到自己的成员。独立验收在 006e9956 [冻结两条路径与验收要求](acceptance/README.md)。

## 交付条件与边界

1. 核实 [安装包](../README-project.md) 和本机依赖后，直接运行程序应进入个人空间。已有委托仍按给定数据目录恢复。因缺少文件无法识别的旧用户目录不得变成新空间。
2. 第一次使用能说出目标、保存原话。用户看到尚未执行、开工还差的岗位和资料。键盘、触控和隐藏预览均不得下单。
3. 记录放入现有私人决策分区。常设七席、BOT 及既有执行成员使用成员库。未任命项目岗位时不能假称施工或审核已经就绪。关闭重开后能查回想法和档案。
4. 个人模式不接执行调度和模型，不接受任命、委托、核准和签收。丢失回执、写入时中断、关键文件缺失均要验证。独立临时项目仍须通过完整工程交付和退回测试。
5. 权限变化不能靠编辑提醒、推测偏好或重开授予。要办理工程，使用单独的明确授权。已讨论过的私人内容不默认交给工程作者。

## 工程分工

个人空间的服务和公共契约由集成负责人在 dev/v9-personal-host 实现，V9 内层由 dev/v9-personal-ui 独立提交。qa/v9-first-run 复现首用体验并负责独立浏览器验收，qa/v9-personal-state 复验持久化和崩溃恢复。本项是安装入口的工程整改，没有借用名册或想法工单的独审签名，也未代用户签收。

原入口的 V9 授权、单次本机连接、成员目录、讨论服务和决策分区复用。5c943602 与 9a75fe05 将入口连接到个人空间。第一次复测发现实体存储在私人分区，在该分区上核对后 7 项通过。独立复核 5c5d2b34 时，第二条保存前中断会使第一条因 SQLite 必须先回滚而无法读取。50131608 在本机获授权的启动阶段用可写事务核对既有记录，禁止自动补建缺失分区。

## 集成验证

浏览器政策拦截本地跳转文件时，5610aa67 在本人终端保留同一条一次性链接。默认启动和 `--link` 直接使用终端，`--browser` 在约 8 秒内未接通时再提示。没有改动本机政策。[独立复测](acceptance/candidate-5610aa67.md)记录六次启动、按钮点击数、七席的延续和仍在的直开限制。

26b6f34e 将个人空间接到集成版，不含尚待独审的 ZM-02 修改。安装包[校验值](acceptance/integration-26b6f34e/zhan-project-26b6f34e.sha256)和下列结果均对应这一版。

| 场景 | 验证结果 |
|---|---|
| 首次使用 | 390 像素[首页](acceptance/integration-26b6f34e/first-home.png)进入[记录页](acceptance/integration-26b6f34e/first-write.png)，一次快捷保存产生连接、讨论各一次，没有工程单 |
| 关闭并重开 | 1280 像素[查回](acceptance/integration-26b6f34e/cold-found.png)与[查看原话](acceptance/integration-26b6f34e/cold-idea.png)，仅连接，浏览器无错误。[两次会话](acceptance/integration-26b6f34e/sessions.json) |
| 工程委托 | [独立临时工程](acceptance/integration-26b6f34e/personal-it-project.log)先退回，再写入两份文件和清单，5 份回执，自动核对通过，冷开下载复算一致 |
| 用户退回 | [隔离工单](acceptance/integration-26b6f34e/personal-it-owner_return.log)重开两单均保留退回，没有签收或升格 |
| 经验与停用 | [隔离工单](acceptance/integration-26b6f34e/personal-it-reuse_browser.log)在签收并授权后提醒共同修改的两份文件，停用后旧单重领与新单均不提醒 |

后三项使用临时测试身份与临时数据，运行脚本为 `scripts/test_zhan_project_kit.py`、`test_zhan_owner_return.py`、`test_zhan_reuse_browser.py`。它们不代表真实用户签收、模型调用或真实工单的独审授权。

[首次和冷开逐页检查](acceptance/paths-26b6f34e/README.md)发现三个空白入口，讨论详情也未说明后续条件。db73acf4 仅在个人空间补上空成果的说明和返回，收起未接通的创作和脉络，说明怎样由本人另行授权工程。集成为 252a92fe。直接从讨论办理受托工程仍未接通。

## 已交出的 Linux 安装包

252a92fe 的[安装包校验值](acceptance/installed-252a92fe/zhan-project-252a92fe.sha256)和[两次启动记录](acceptance/installed-252a92fe/sessions.json)已冻结。Chromium 156 在 390 像素[记录想法](acceptance/installed-252a92fe/first-idea.png)，停机后 1280 像素[重新找回](acceptance/installed-252a92fe/cold-found.png)。两次均无浏览器错误、没有工单，liveDispatch 均为 false。一次性链接可用时间分别为 12.334 秒和 11.492 秒。第二次含默认浏览器未接管后的等待。不同负载、不同入口，各一次，不能据此计算提速或分位数。

在同一安装包重复运行三项工程检查。[两处修改加清单](acceptance/installed-252a92fe/personal-final-project.log)第一版被退回，补齐后 5 份回执核对通过。[两次退回](acceptance/installed-252a92fe/personal-final-owner_return.log)均未签收。[经验停用](acceptance/installed-252a92fe/personal-final-reuse_browser.log)后不再提示旧关联。这三项使用临时数据和测试身份。个人想法如何由本人明确带入工程由 [ZM-04](../ZM-04/README.md) 跟进。

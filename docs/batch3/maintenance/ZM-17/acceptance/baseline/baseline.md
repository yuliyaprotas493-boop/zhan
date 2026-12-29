# ZM-17 旧版独立浏览器实测

版本 `f8aff785b73ae9bdb9d6e6f9e7421ada5cb565ff`，Linux Chromium 156.0.8078.79。ZIP 的 SHA-256 为 `44c747c7ec1054493516007c14f20ce3f408ffd05981c43c3779af1cdb31bfe7`。见[冻结条件](criteria.md)、[方法、边界和故障](baseline-method.md)及[逐案统计](baseline.json)。

| 入口 / 像素 | 导航选择 | 执行确认 | 从已保存 | 从首页 | 另填表 | 另选文件 | 独审领件后个人页 |
|---|---:|---:|---:|---:|---:|---:|---|
| [已有 1280 × 900](baseline-existing-1280/result.json) | 5 | 2 | 7 | 9 | 0 | 0 | [`g-2fdf98c1ba`](baseline-existing-1280/06-after-inspect.png) |
| [已有 390 × 844](baseline-existing-390/result.json) | 5 | 2 | 7 | 9 | 0 | 0 | [`g-e308f6689f`](baseline-existing-390/06-after-inspect.png) |
| [新建 1280 × 900](baseline-new-1280/result.json) | 6 | 2 | 8 | 10 | 2 | 3 | [`g-7217baa665`](baseline-new-1280/06-after-inspect.png) |
| [新建 390 × 844](baseline-new-390/result.json) | 6 | 2 | 8 | 10 | 2 | 3 | [`g-5dd5d5d21b`](baseline-new-390/06-after-inspect.png) |

“从已保存”合计含执行确认，终点是明确允许接收后返回个人空间。“从首页”再加“说说我的想法”和“仅讨论”，另有一次原话输入。已有工程的开项准备不计入交办。手机宽度为触摸模拟。

- 已有工程依次点 交给受托工程 → 晨间报表 → 打开并交办 → 返回工作台 → 菜单与对话 → 返回个人空间 → 返回并接收回件。
- 新建工程依次点 交给受托工程 → 新建工程 → 核对授权范围 → 授权新建并交办 → 返回工作台 → 菜单与对话 → 返回个人空间 → 返回并接收回件。

四次各自使用新个人目录及两份不同的测试身份。预览时都看到原话、两份文件及两人的公开身份，接收范围和退出后的行为在交办后的[返回确认](baseline-existing-390/04-grant.png)另行显示。每个工程的 4 张额度使用了 1 张。独审分别从独立原件领到作者交回的同一批两份文件，标题已从月报改为周报，英文说明未动。原单与开项原件摘要保持一致。全部停在等待独审的第一轮，无独审裁决和用户签收。

四个正式用例使用相同脚本 `bc1bdd3faa807a0c7a61e08f4073322a049beaa72ecc640f9d13910be12cd688`。早期调试记录 probe01、probe02 和 probe03 全部保留，未重复计入正式对照。probe01 的个人页即时截图曾滞后，probe02 在开项前被测试代码误拦，probe03 在修正守卫前走完新建桌面路径。四案复算可在本目录运行 `python3 -B audit.py`，目录完整性用 `sha256sum -c baseline.sha256`。维护项目自身的验收与实际用户签收仍由各自的负责人决定。

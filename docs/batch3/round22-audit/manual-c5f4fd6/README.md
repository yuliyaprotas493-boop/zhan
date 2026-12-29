# 手工版清空按钮的三主题回归

测试 c5f4fd6c1dcc7a8c6e29c7ac11659dfbac730578 的 Linux 新包，ZIP SHA-256 为 b89ae38598449fd4beb459c09d8bb519c0515a3dcdc945b3dd6e9d2ae6cfec93。发行包在新建的真实本机样例中以 320×568 Chromium 触摸模拟复测。前一轮的普通文字对比度问题在六个观察点均已修正。未覆盖实体手机键盘，也不代替其他组件的无障碍测试。

将 PYTHONPATH 指向 e2aab1b 的 scripts，运行 `python3 -Bu contrast.py "$KIT"`，KIT 是解压后的 zhan-local。每种主题打开新的想法，分别测量清空和撤销清空。截取实际可见按钮内部区域，取最常见的两个实色，按 sRGB 相对亮度计算对比度。浅色 6.573，深色 6.214，暖纸 6.312。两种状态均高于 4.5。截图 SHA-256 在日志中，原图留于本机 /workspace/scratch/audit22/manualc5/。

这项测试针对手工变更，独立于生成候选与盲测。未签署通过或签收。

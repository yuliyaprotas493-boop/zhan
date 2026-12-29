# 新基线 77bedf6 独立前测

这是第六题同题公开回归，更换基线单独记账。完整 V9 目录 36 项逐项与新授权原件核对；开单主机版本 7d1b085。新基线中 WishList 组件第 126 行、分组第 142 行、标题第 153 行。SpaceViews 第 37 行为全部想法，第 107 行为首页最近想法。组件原有权限判断不等于本次筛选功能。

独立克隆检出 77bedf6d8985c65d87447aa4e307cfa9c60b088e，使用 TypeScript 5.9.3、Vite 和本机包构建脚本。三个 Rust 产物按 a01a3da 的 manifest 核对，该版与新基线的三个 Rust 源目录无改动。真实 Chromium 运行 blind6/check.py 和 open_list_revocation.py，未加改动就已能在撤权后清除内容，缺少标题筛选。旧 32 文件基线未获修复，不可合并为同一次成功。

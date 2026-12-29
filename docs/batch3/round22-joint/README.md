# 三份 V9 交付在同一份旧版中的复算

[前次逐项独审](../round22-audit/controls31/README.md)分别验证了单项输出。这里保留这些输出的原字节，再做一次联合构建和浏览器回归。交付者、运行副本和本次观察的范围分开记录，三份独审签名均只覆盖各自原件。未签联合包，未代用户签收，未重新派工、运行模型或使用生产数据。此次只测已公开的三项。

## 证据与边界

- 基线为 `87f44477a7b50bc913c79439b01b572b52e7801b` 的 V9 共 36 份原件，复算工具与原检查脚本取自 `e849b7cbaac8db14c8aab0b9e176d6a8e424a7eb`。外部指定的三份独审公钥分别固定摘要。复算调用现有离线验签器，另逐件核对签署请求内 36 个来源摘要、之前浏览器下载的交付摘要及 ZIP 的修改前后原文。
- 临时副本中的改动来自 `changes.zip` 的“修改后”目录，分别为 AiBook.tsx、ShellChrome.tsx 和 Wishes.tsx。三处路径不同，未编辑或拼接任何交付内容。使用同一台 Linux 的本地依赖和旧版源码编译的三个 Rust 程序。TypeScript 5.9.3 检查独立入口的导入图，Vite 7.3.1 生产构建一次。解压时核包内清单，并与刚产出的三份网页文件逐字节比对。[构建日志](run/build.log)所记临时试验包 SHA-256 为 `077f95563c2dbf1928b54b3d373c939e06723858cee9bbd6135fee000b66a12d`。试验包内 revision 只标识底版，具体改动以[三组哈希及验签摘要](run/report.json)为准。
- 所有检查使用同一个解压目录的同一份网页。各脚本使用新临时资料与隔离的 Chromium 156.0.8078.79。9、10、11 号脚本及其依赖按 Git 原字节复制到临时目录运行。独立补测 `wide.py` 在一个会话中连用三项。未测试真人读屏、实体手机、系统软键盘、面板外的浏览器后退手势或后续版本功能。

## 联合结果

七个脚本均以 0 退出。最后再次比对联合文件集，再逆序写回三份交付包内“修改前”字节，与最初 Git 的文件名和内容逐一比较。**36 / 36 全部恢复**，联合阶段只有三份目标文件变化。[report.json](run/report.json) 的 SHA-256 为 `f4441be5a8a9eb08cd137fa1e4fa49a3e5a8721441aa134f1c3fee2cd22cfc1c`。

| 观察 | 结果 |
|---|---|
| [9 号](run/check9/result.log) | 390 宽从全局打开[对话](run/check9/chat.png)，按 Esc、轻点返回均回到全局。 |
| [10 号](run/check10/result.log) | 依次选深色、暖纸、浅色，[完整无障碍树](run/accessibility/result.log)中三次均仅当前主题按钮 pressed 为真。 |
| [11 号](run/check11/result.log) | 三件想法由[2 / 1](run/check11/list2.png)移至[1 / 2](run/check11/list1.png)，三件均可再打开。 |
| [分组搜索](run/groups/result.log) | 320 宽核四件想法，双组、单组、无匹配、清空和移组后复查符合预期。搜索未增加写请求。 |
| [窄屏](run/touch/result.log) | 320 宽返回按钮 44 × 44 像素，九点均命中。触控、Esc、对话与脉络往返均保留[表情及多行草稿](run/touch/320-draft.png)，零写请求。 |
| [宽屏同会话](run/wide/result.log) | 1280 宽新建两条想法并暂停一条，选暖纸后在[对话面板](run/wide/conversation.png)内滑动往返，轻点返回和 Esc 均回到[原分组](run/wide/ideas.png)。主题、草稿和 1 / 1 计数保留，除最初三次操作外未新增写请求。 |

## 本地重放

在已安装 TypeScript、Vite、React、Python Playwright、cryptography、Chromium 和 Rust 的 Linux 仓库根目录运行。D 为三份指定证明包及其公钥的目录，OUT 为不存在的新目录。实测使用本机子进程回收器监督。这里的临时依赖目录可使用已核对的同版本构建目录替代。

```sh
set -eu
T=$(mktemp -d)
git archive 87f4447 backend/{core-rust,genkernel-rust,runtime-rust,stage-e-json-rust} shared/orca-artifact-word-ranges.json | tar -x -C "$T"
cp -a node_modules "$T/"
for lib in core-rust genkernel-rust runtime-rust; do
  cargo build --offline --release --manifest-path "$T/backend/$lib/Cargo.toml"
done
python3 -IB docs/batch3/round22-joint/replay.py "$D" "$T" "$OUT"
```

证明包名为 `zhan-tap-return-proof.zip`、`zhan-theme-reader-proof.zip`、`zhan-group-counts-proof.zip`，依次配 `zhan-reviewer-touch31.json`、`zhan-reviewer-theme31.json`、`zhan-reviewer-groups31.json`。程序只在短期新建的 Git 工作树内写入改动，结束后撤掉临时树。报告的 files 数组依次为初始、联合、回退三次摘要。

# 2cd3940 的对话与想法列表

在 Linux 用 `2cd3940907f0863681df9a4535d6b23efe8ed1ca` 的源码、Vite 生产构建与本地发行二进制打包。ZIP SHA-256 为 `f20bc32d5c0ce67227eb992e1848f77e6b6d049b8a18defa95c13736bd6a362d`。Chromium 156.0.8078.79，每档新解压、新数据和新浏览器上下文。原始观测见 [results.jsonl](results.jsonl)。

## 看到的现象

- **同页返回保留草稿，宽屏可以滑回空白页。** 在全局进入对话，使用 Chromium 输入法合成中文，再输入表情、Shift+Enter 和第二行。点返回、聚焦输入框后按 Esc、用键盘选创作和对话、在面板内滑到脉络并滑回，重开后逐字校验均相同。320×640、390×844 两档全宽 85% → 15% 往返均切换正确。1280×800 的[面板](screens/draft-1280.png)只占 x=425 至 855，781 与 498 间往返正常。全宽手势从 1088 和 192 开始，两次均落在面板外。首滑仍是对话，反向触发浏览器回到 `about:blank`，再前进重开时[已发消息仍在，未发草稿丢失](screens/after-forward.png)。面板宽度和滑动容器见 `styles/prototype-v9.css:4584,1485`，原稿由 `useMuseV9State.ts:100` 的组件状态持有。不能据此推断所有浏览器的后退行为。
- **搜索刷新时会打断输入。** 甲页搜索“摄影”，乙页把不相关的“山里出游”改为暂时放下。甲页的真实列表 GET 暂留 500ms 后放行，没有伪造响应。[之前](screens/before-refresh.png)有焦点，[读取中](screens/during-refresh.png)搜索框、分组和结果全部消失，[读回后](screens/after-refresh.png)原有字词及计数正确，继续输入“课”仍显示“摄影”。`WorkbenchApp.tsx:148` 的 notes 通知经 `discussions.ts:105–110` 清空快照，`Wishes.tsx:143` 据空列表卸载输入框。同一批 DOM 变化未见有结果无标题，分次取样可能横跨重新读取。搜索本身新增写请求为 0。
- **发送只存本地，附件无反应。** 三档触控点击“添加附件”均无文件选择器、弹窗或对话区可访问树变化。箭头和 Enter 分别追加[一条本人消息](screens/messages-320.png)，清空输入，整段对话操作新增写请求为 0。代码见 `AiBook.tsx:177,193,201`、`useMuseV9State.ts:281–304` 和 `storage.ts:79–81`。没有向组织交办或获得回复。

## 复算

使用本地可信 ZIP，在已安装 Python Playwright 与 `/usr/bin/chromium` 的 Linux 上运行。实测由本机子进程回收器监督，服务只用临时回环地址。默认模式记录已知现象，额外的焦点检查在此版本会失败，提示“刷新期间搜索输入中断”。

```sh
python3 -B scripts/test_zhan_book_navigation.py "$KIT" --images 新目录
python3 -B scripts/test_zhan_book_navigation.py "$KIT" --require-focus
```

未测试实体手机或真实输入法候选窗，未启动模型、签署或修改产品文件。

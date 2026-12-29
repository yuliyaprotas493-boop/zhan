# 绽 · 离线实测验收簿

一个 HTML 文件内含两次不同的本机演练。第十二轮查重默认展示交付页，点左侧步骤或用左右键回看，可放大 V9 原图、读五份样本、下载当时取得的 DUPLICATES.json。切到「七席与履历」查看第十一轮的任期和校验清单。回放不能连接工作区、请求审批或签收。

在有两轮证据的仓库根目录构建。需要 Python 3 和已有的 cryptography。下面的临时目录只放生成文件。浏览器允许本地 HTML 时可直接打开。若设备限制本地页面，请按设备许可使用回环访问。此处只实测了回环。

```sh
folder=$(mktemp -d)
python3 docs/batch3/round12-replay/build.py --repo . --output "$folder/replay.html"
python3 -m http.server --bind 127.0.0.1 --directory "$folder" 8765
```

访问 `http://127.0.0.1:8765/replay.html`，用完按 Ctrl+C。构建器仅取固定路径和两份已锁定摘要的清单所指原件，核对整批 SHA-256、签名和六份回执。换批次须重新人工审核材料。含内部路径的原始回执、日志和私有工作区均不嵌入。生成文件请另存，不纳入版本库。

「在本机复验」需要 Web Crypto 的 Ed25519 支持。用内置公钥验 11 份批准、1 份退回，核对五份文件的路径、摘要、字节数、两组内容、补证与下载原件，并对照九张截图的内置摘要。截图未签名。整页来源、公钥归属和审查者独立性需另行确认。同家族独审没有替用户签收。完整证据另见[第十二轮](../round12/README.md)。

回归需本机已有 Playwright 和 Chromium。运行 `python3 docs/batch3/round12-replay/test_replay.py --repo .`，可加 `--chromium /path/to/chromium`。测试只向回环提供内存文档，检查四种宽度、两章节、下载字节、复验异常与不支持的环境。

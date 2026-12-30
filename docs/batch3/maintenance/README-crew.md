# 在个人空间准备本机群答

**先准备两套引擎、两个客户端文件和一份原压缩包。** OpenCode 使用 Qwen3 4B，Codex 使用 Qwen2.5 Coder 7B。可以单问，也可以让二者依次回答。启用这项功能时五项都要提供。默认关闭，普通个人空间可跳过。

在解压后的 `zhan-project` 目录运行以下命令查看清单。核对工具不安装、不联网、不搜索客户端、不运行模型或客户端，不改动文件。只有仓库时，把下文的 `tools/` 换成 `scripts/`，把 `engine-setup/` 换成 `docs/batch3/round22-engine/`。

```sh
python3 -IB tools/zhan_crew_setup.py
```

需要 Linux x86_64、支持 AVX2 的处理器、glibc 2.39+、Python 3.11+ 和 cryptography。系统需有 `/usr/bin/python3`（3.11+）、`/usr/bin/bwrap`、`/usr/bin/git` 和 `/usr/bin/openssl`。bubblewrap 需支持 `--ro-bind-fd` 和 `--unshare-all`，允许隔离网络与挂载文件。若系统不允许，请停用本机群答，保留原有安全设置。

## 1. 选择正确的原件

请从可信来源自行取得下列固定版本。点击外部链接会联网。若已有原件，可完全离线操作。将文件放在应用、引擎和个人数据目录外的私有目录中。不要把账号、密钥或登录目录交给核对工具。

| 原件与来源 | 实际交给绽的文件 | 字节数 |
| --- | --- | ---: |
| [OpenCode 1.19.6 标准 Linux x64 包](https://registry.npmjs.org/opencode-linux-x64/1.19.6) | 从 `opencode-linux-x64-1.19.6.tgz` 取出 `package/bin/opencode` | 215845040 |
| [Codex 0.180.0 Linux x64 包](https://registry.npmjs.org/@openai%2Fcodex/0.180.0-linux-x64) | 从 `codex-0.180.0-linux-x64.tgz` 取出 `package/vendor/x86_64-unknown-linux-musl/bin/codex` | 317412152 |
| [llama.cpp b13721 Ubuntu x64](https://github.com/ggml-org/llama.cpp/releases/download/b13721/llama-b13721-bin-ubuntu-x64.tar.gz) | 保留完整的 `llama-b13721-bin-ubuntu-x64.tar.gz` | 24831642 |

前两个链接是 npm 官方注册表的版本记录。按其中的 `dist.tarball` 找归档，核对 `dist.integrity` 后用归档工具提取表中的单个文件，分别存为 `opencode` 和 `codex`。无需执行安装脚本。OpenCode 的 baseline、musl 版及两个客户端的 npm 启动脚本均不适用。三份文件须归本人所有、无软硬链接、无特殊权限，组和其他用户不可写。两个客户端文件需允许本人执行。

**第三份必须保留原包。** 引擎目录不含 Codex 用的 llama-server。即使之前已通过 `prepare.py --download` 建好引擎，也要另备原包。不要传入客户端的 tgz、解压目录、服务器程序或重新打包的文件。

以下 SHA-256 按上表顺序对应实际使用的两个可执行文件和完整的 llama.cpp 压缩包。

```text
aab0a58cd7fc5a1f17495b76c08e79989d331653d8b63156aca2f6e9e36d1173  opencode
046cfe6da4cb02263537141873d63f8a7b457062aabc4a47d99a08c37ccec51b  codex
c88b424a2f51751706c078811b5927c11c2d7d22b720678470d06caf86cad8ac  llama-b13721-bin-ubuntu-x64.tar.gz
```

## 2. 准备引擎

已有两套合格引擎时跳过本节。否则按 `engine-setup/README.md` 取得两份 GGUF 并核对许可。下例假设原件都在本人私有的 `$HOME/zhan-originals`。这两个准备命令分别创建新目录，另需约 2.6 GB 和 4.8 GB 空间。两次共用上表第三份文件。

```sh
python3 -IB engine-setup/prepare.py --output "$HOME/zhan-engine" \
  --archive "$HOME/zhan-originals/llama-b13721-bin-ubuntu-x64.tar.gz" \
  --model "$HOME/zhan-originals/Qwen3-4B-Q4_K_M.gguf"
python3 -IB engine-setup/prepare.py --coder --output "$HOME/zhan-coder" \
  --archive "$HOME/zhan-originals/llama-b13721-bin-ubuntu-x64.tar.gz" \
  --model "$HOME/zhan-originals/qwen2.5-coder-7b-instruct-q4_k_m.gguf"
```

## 3. 核对后自行决定是否启动

在私有终端使用无链接的绝对路径。命令行可能留在终端历史或进程列表中。示例用 `--show-command` 在核对成功后显示含路径的启动命令，去掉该选项就只看核对结论。请勿录屏、转发或记录私人路径。

```sh
python3 -IB tools/zhan_crew_setup.py \
  --chat-engine "$HOME/zhan-engine" --chat-alternate "$HOME/zhan-coder" \
  --crew-local "$HOME/zhan-originals/opencode" "$HOME/zhan-originals/codex" \
    "$HOME/zhan-originals/llama-b13721-bin-ubuntu-x64.tar.gz" \
  --crew-calls 2 --show-command
```

核对会读取两套引擎的清单与文件，并按应用启动规则核验三份原件。通过只表示本次文件和配置校验成功。实际隔离、硬件兼容与回复效果仍需运行确认。若要启用，先停止原进程，再单独运行显示的命令。进入个人空间，在「频道任务」中找到「本机顺序群答」，核对客户端和次数后再授权提问。

`--crew-calls` 是本空间累计上限，范围为 1 至 1000。单问占一次，顺序群答占两次，结果不明的调用仍占用次数，重启不重置。示例的两次足够新空间做一次顺序群答。两路都使用 Qwen 本机推理，不消耗平台订阅次数，不能充当跨模型家族的独立评审。

## 许可范围

[OpenCode 项目](https://github.com/anomalyco/opencode/blob/v1.19.6/LICENSE)和 [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/b13721/LICENSE)采用 MIT 许可，[Codex](https://github.com/openai/codex/blob/rust-v0.180.0/LICENSE)和这两份 Qwen 权重采用 Apache-2.0。组件另行使用或分发时请核对对应版本的许可、第三方声明、版权和修改说明。这些许可不授予绽试用包的再分发权、他人数据使用权或平台服务授权。

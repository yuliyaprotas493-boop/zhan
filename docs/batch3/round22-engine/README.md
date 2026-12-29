# 准备本机模型

本机笔记、文件校验和材料对照可以跳过这一步。需要 BOT 回复或进行模型研讨时，在项目版 `zhan-project` 目录下运行 `python3 -IB start.py start --browser --chat-engine "$HOME/zhan-engine"`，在「本机模型与用量」中设置本次可用次数。已有本版通过核验的引擎目录时，请直接指定该目录。若使用演练版的本机研发功能，按演练版启动说明使用 `--develop`。

需要 Linux x86_64、Python 3.11 或更新版本。默认选择 Qwen3-4B，请另留至少 2.6 GB 空间。选择 Qwen2.5-Coder-7B 则至少留 4.8 GB。输出目录应尚不存在，父目录已存在且由本人控制。将引擎、原件、演练数据和源码副本分别放在试用包外。不要改动解压目录或把引擎放进去。

## 找到准备工具

只有 ZIP 时，先从可信渠道核对压缩包摘要，解压后进入项目版的 `zhan-project` 或演练版的 `zhan-local`。本文其余命令都在此目录运行。

```sh
python3 -IB engine-setup/prepare.py --help
```

有仓库源码时，在仓库根目录运行，把下面命令中的 `engine-setup/prepare.py` 换成 `docs/batch3/round22-engine/prepare.py`。两处使用的是同一份脚本。脚本不启动模型，不安装系统软件，不覆盖已有目录。

## 已有官方原件，全程离线

将路径换成实际原件的位置。要准备默认模型，请使用以下命令。

```sh
python3 -IB engine-setup/prepare.py --output "$HOME/zhan-engine" \
  --archive "$HOME/Downloads/llama-b13721-bin-ubuntu-x64.tar.gz" \
  --model "$HOME/Downloads/Qwen3-4B-Q4_K_M.gguf"
```

要改用编程模型，请加 `--coder`，使用对应的模型文件和独立的新目录。

```sh
python3 -IB engine-setup/prepare.py --coder --output "$HOME/zhan-coder" \
  --archive "$HOME/Downloads/llama-b13721-bin-ubuntu-x64.tar.gz" \
  --model "$HOME/Downloads/qwen2.5-coder-7b-instruct-q4_k_m.gguf"
```

缺少原件或文件不匹配时，脚本会停止，不会自动下载。成功后会打印版本指纹。把整个输出目录交给 `--develop`。不要在里面添加插件、日志或工作文件。

## 仅在你决定联网获取原件时使用

下面的命令会联网。默认启动、查看帮助和上面的离线装配都不会下载。明确选择 `--download` 才会请求下列官方公开地址及相应文件分发服务，无需令牌。脚本不读取用户项目。

```sh
python3 -IB engine-setup/prepare.py --output "$HOME/zhan-engine" --download
```

默认约下载 2.52 GB。若选择编程模型，请另加 `--coder` 并将输出目录改成 `"$HOME/zhan-coder"`，约下载 4.71 GB。网络不通或分发地址变化时，可转用本地原件。

## 固定来源与边界

- [llama.cpp b13721 Ubuntu x64 官方归档](https://github.com/ggml-org/llama.cpp/releases/download/b13721/llama-b13721-bin-ubuntu-x64.tar.gz) 共 24,831,642 字节。SHA-256 为 `c88b424a2f51751706c078811b5927c11c2d7d22b720678470d06caf86cad8ac`。保留归档内 [MIT 许可](https://github.com/ggml-org/llama.cpp/blob/9835ebd03ce75497e8c6ab04397d1ef4a5c47ebe/LICENSE) 为 `LICENSE`。只按白名单复制普通文件，四个带版本的库按加载器使用的名字存放。保留 14 个 CPU 变体，不含 RPC、服务器或其他命令。
- [Qwen3-4B Q4_K_M 官方权重](https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/bc640142c66e1fdd12af0bd68f40445458f3869b/Qwen3-4B-Q4_K_M.gguf) 共 2,497,280,256 字节。SHA-256 为 `7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5`。同目录 `QWEN-LICENSE` 保留[该版本 Apache 2.0 许可](https://huggingface.co/Qwen/Qwen3-4B-GGUF/raw/bc640142c66e1fdd12af0bd68f40445458f3869b/LICENSE)，仅将换行统一为 LF。
- [Qwen2.5-Coder-7B-Instruct Q4_K_M 官方权重](https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF/resolve/13fb94bfda8c8cf22497dc57b78f391a9acb426a/qwen2.5-coder-7b-instruct-q4_k_m.gguf) 共 4,683,073,536 字节。SHA-256 为 `509287f78cb4d4cf6b3843734733b914b2c158e43e22a7f4bf5e963800894d3c`。脚本旁的 `QWEN-CODER-LICENSE` 为[该版本 Apache 2.0 许可原件](https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF/raw/13fb94bfda8c8cf22497dc57b78f391a9acb426a/LICENSE)，SHA-256 为 `832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e`。装配时保存为输出目录中的 `QWEN-LICENSE`。两种许可的版权年份有别，不能交换使用。
- 仍依赖本机受信任的加载器、glibc、libstdc++、libgcc、OpenMP 和 OpenSSL 3 等。另行分发时须核对实际附带组件及第三方声明，保留适用许可、版权和归属说明，标明修改。主项目许可不涵盖全部第三方组件。

## 许可和使用范围

两个指定版本的模型分别附有 Apache 2.0 许可，llama.cpp 按 MIT 许可提供。这些许可允许在满足条款的情况下商用。请分别核对原文，并在另行分发时保留所需版权、许可、归属声明和修改说明。它们不授予你对绽试用包、源码副本或处理数据的商业使用或再分发权。本试用包仅供本人本机演练。

## 在本机复核

可在解压后的 `zhan-local` 或仓库根目录运行下列命令。只有仓库含有额外的单元测试 `stage_e.test_offline_assets`。

```sh
PYTHONPATH=backend python3 -B -c 'from pathlib import Path; from stage_e.offline_assets import verify; print(verify(Path.home() / "zhan-engine")["fingerprint"])'
```

2026-12-26 用已下载原件离线装配并复核 23 个文件通过。Qwen3-4B 固定指纹为 `225794cf9ed2f24457896638ef6d3f7ba450aba760e6326dced9e5be26a05eb3`，按相对路径排序，对各行“文件 SHA-256、两个空格、相对路径、换行”的 ASCII 字节整体计算 SHA-256。Qwen2.5-Coder-7B 的固定指纹为 `5cb44080f1c8ff4203cf5ee28001121884a475778a9c9b6fd6074042db1b21d7`，可将上面复核命令中的 `zhan-engine` 替换为 `zhan-coder`。核验只确认文件身份，不代表推理质量或性能已验收。

同进程首次按绝对路径完整核验，随后重新打开目录并核对清单、设备号、文件身份、权限、大小及纳秒时间戳。变更后需重启再核验。调用方应在使用前后复查，设工作目录为 `bin`，使用干净的子进程环境。不要传入外部库搜索路径或插件变量。该校验依赖可信本机、私有目录和可靠的文件系统元数据，无法隔离持有同一用户权限且可在校验与执行之间改写文件的进程。

"""绽 · 个人空间本机群答。无参数列准备清单，给齐参数后仅离线核对。"""
import argparse
from importlib.util import find_spec
import os
from pathlib import Path
import shlex
import sys


HERE = Path(__file__).resolve()
ROOT = HERE.parents[1]
PACKAGED = HERE.parent.name == "tools"
START = ROOT / ("start.py" if PACKAGED else "scripts/zhan_project.py")
PREPARE = "engine-setup/prepare.py" if PACKAGED else "docs/batch3/round22-engine/prepare.py"
MANUAL = "README-crew.md" if PACKAGED else "docs/batch3/maintenance/README-crew.md"
ORIGINALS = (("OpenCode", 215845040), ("Codex", 317412152), ("llama.cpp 原压缩包", 24831642))
GUIDE = f"""本工具不搜索客户端、不联网、不安装、不运行模型、客户端或隔离命令。
需要 Linux x86_64、支持 AVX2 的处理器、Python 3.11+ 和 cryptography。
项目包需 glibc 2.39+。需 /usr/bin 下的 python3（3.11+）、bwrap、git、openssl，
以及允许 bubblewrap 隔离网络和挂载文件的系统。核对不会实际测试隔离或推理。

在应用和个人数据目录外，按本人适用的许可自行准备以下官方原件。
1. OpenCode 1.19.6（项目 MIT），npm opencode-linux-x64@1.19.6
   取 package/bin/opencode，勿选 baseline、musl 或 npm 启动脚本。
2. Codex 0.180.0（项目 Apache-2.0），npm @openai/codex@0.180.0-linux-x64
   取 package/vendor/x86_64-unknown-linux-musl/bin/codex。
3. llama.cpp b13721 Ubuntu x64（MIT），保留原压缩包，勿解压重打包。
   https://github.com/ggml-org/llama.cpp/releases/download/b13721/llama-b13721-bin-ubuntu-x64.tar.gz
   三份文件需本人持有、无链接和特殊权限，组和其他人不可写，两个客户端本人可执行。
4. 按 {PREPARE} 同目录 README.md 用 --archive 指定上述原包，
   配合 --model 和 --output 分别准备 Qwen3-4B-Q4_K_M 与
   Qwen2.5-Coder-7B-Instruct-Q4_K_M（后者加 --coder），两者均为 Apache-2.0。
   传入两个独立的引擎目录。即使用过 --download，也需另备第 3 项原包。

许可适用于各自组件，不包含绽的再分发权或平台服务授权。详见 {MANUAL}。
在私有终端给齐下列参数，使用无链接的绝对路径。请勿传账号、凭据或问题内容。
python3 -IB {HERE.parent.name}/{HERE.name} --chat-engine 引擎4B --chat-alternate 引擎7B \\
  --crew-local OpenCode文件 Codex文件 llama原压缩包 --crew-calls 2"""


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally echoes unknown flags and invalid values, including private paths.
        self.print_usage(sys.stderr)
        self.exit(2, "请按 --help 给齐参数，每项只指定一次。累计次数为 1 至 1000 的整数。\n")


def _arguments(argv):
    parser = _Parser(prog="zhan_crew_setup.py", allow_abbrev=False, description=__doc__,
                     formatter_class=argparse.RawDescriptionHelpFormatter, epilog=GUIDE)
    parser.add_argument("--chat-engine", metavar="DIR", type=Path, action="append", required=True,
                        help="Qwen3 4B 引擎目录")
    parser.add_argument("--chat-alternate", metavar="DIR", type=Path, action="append", required=True,
                        help="Qwen2.5 Coder 7B 引擎目录")
    parser.add_argument("--crew-local", nargs=3, metavar=("OPENCODE", "CODEX", "LLAMA_TGZ"),
                        type=Path, action="append", required=True, help="两份可执行文件和一份原压缩包")
    parser.add_argument("--crew-calls", metavar="N", type=int, action="append", required=True,
                        help="个人空间累计上限，单问占 1 次，顺序群答占 2 次，重启不重置")
    parser.add_argument("--show-command", action="store_true",
                        help="核对成功后在终端显示含本人路径的启动命令，默认隐藏")
    if not argv:
        parser.print_help()
        return None
    args = parser.parse_args(argv)
    for key in ("chat_engine", "chat_alternate", "crew_local", "crew_calls"):
        values = getattr(args, key)
        if len(values) != 1:
            parser.error(key)
        setattr(args, key, values[0])
    if not 1 <= args.crew_calls <= 1000:
        parser.error("crew_calls")
    return args


def _system():
    if sys.platform != "linux" or os.uname().machine != "x86_64" or sys.version_info < (3, 11):
        return "需要 Linux x86_64 和 Python 3.11 或更新版本。"
    if find_spec("cryptography") is None:
        return "项目启动需要 Python 的 cryptography 依赖。"
    if PACKAGED:
        libc = (os.confstr("CS_GNU_LIBC_VERSION") or "").split()
        if len(libc) != 2 or libc[0] != "glibc" or tuple(map(int, libc[1].split("."))) < (2, 39):
            return "项目包需要 glibc 2.39 或更新版本。"
    for name in ("python3", "bwrap", "git", "openssl"):
        path = "/usr/bin/" + name
        if not os.path.isfile(path) or not os.access(path, os.X_OK):
            return f"请检查 /usr/bin/{name} 是否可执行。"
    return None


def _check(args):
    from stage_e import crewvela_service as service
    from stage_e import offline_assets as assets

    models = ((args.chat_engine, "4B", assets.FINGERPRINT),
              (args.chat_alternate, "7B", assets.CODER_FINGERPRINT))
    for path in (args.chat_engine, args.chat_alternate, *args.crew_local):
        if (not str(path).isprintable() or not path.is_absolute() or ".." in path.parts
                or path.is_relative_to(ROOT) or ROOT.is_relative_to(path) or path.resolve() != path):
            return "请使用应用目录外的绝对路径，不能含链接、上级跳转或控制字符。"
    # Catch common packaging mistakes before reading several GB. Only configure can accept the files.
    for path, (name, size) in zip(args.crew_local, ORIGINALS, strict=True):
        if not path.is_file() or path.stat().st_size != size:
            return f"请按 --help 核对 {name}，应为 {size} 字节的普通文件。"
    for path, label, fingerprint in models:
        try:
            if assets.verify(path)["fingerprint"] != fingerprint:
                raise ValueError
        except ValueError:
            return f"请核对 {label} 引擎的版本、目录内容和权限。请传入准备好的目录。"
    try:
        service.configure(dict(root=args.chat_engine, alternate=args.chat_alternate),
                          args.crew_local, args.crew_calls)
    except ValueError:
        return "本机群答配置未通过。请核对原件摘要、文件归属、链接数、执行权限及隔离条件。"
    return None


def main(argv):
    args = _arguments(argv)
    if args is None:
        return 0
    if args.show_command and (not sys.stdout.isatty() or not str(START).isprintable()):
        print("启动命令含私人路径，只能在私有终端显示。仅核对请去掉 --show-command。", file=sys.stderr)
        return 2
    try:
        issue = _system() or _check(args)
    except ImportError:
        issue = "请使用完整项目包，并核对 Python 运行依赖。"
    except (OSError, RuntimeError, ValueError):
        issue = "无法核对本机条件，请检查系统、路径、权限和原件。"
    if issue:
        print(issue, file=sys.stderr)
        return 1
    print("两套引擎和三份原件已通过本机群答配置核对。未启动应用、测试隔离或消耗次数。")
    if args.show_command:
        print(shlex.join(["python3", "-IB", str(START), "start", "--browser",
                          "--chat-engine", str(args.chat_engine), "--chat-alternate", str(args.chat_alternate),
                          "--crew-local", *map(str, args.crew_local), "--crew-calls", str(args.crew_calls)]))
    return 0


if __name__ == "__main__":
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        sys.exit("请用 python3 -IB 运行本机群答核对工具。")
    sys.path.insert(0, str(ROOT / "backend"))
    sys.exit(main(sys.argv[1:]))

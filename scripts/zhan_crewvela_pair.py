"""绽 · 在隔离目录通过 CrewVela 使用官方 OpenCode 1.19.6 与 Codex 0.180.0。

仅 Linux x86_64，需 bubblewrap、git、openssl 及本人已有的官方原件。
--denied 核对真实零额度拒绝，不挂载模型。--enable-local 按选择明确限定 1 或 2 次。
--verify --out 原目录 仅复核原始结果与协议回执。所有输出文件含私人内容，请勿分享。
"""
from argparse import ArgumentParser
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic


REPO = Path(__file__).resolve().parents[1]
# Import closure of the original codex_route. Never mount the repository, a
# user configuration or a parent directory of a supplied asset wholesale.
EXTRA = (
    "backend/crewvela/crewvela_adapter.py", "backend/batch_check.py",
    "backend/stage_e/crewvela_local.py", "backend/stage_e/crewvela_pair.py", "backend/stage_e/crewvela_codex.py",
    "backend/collector/core_decisions.py", "backend/collector/organization.py", "backend/collector/quota_evidence.py",
    *("backend/orca/"+name+".py" for name in (
        "bot_continuity acp_conversation_store acp_images ag_ui durable_files spend_limits spend_history "
        "spend_stages spend_account spend_intent capacity_slots pool_capacity worker_memory receipt_recovery "
        "acp_reuse model_resources resource_config dispatch_routes").split()),
)


def _execute(args, question, stack):
    from stage_e.crewvela_pair import CHOICES, MEMBER, PIN, assets, codex, require
    from zhan_acp_local import MOUNTS, _file
    members = CHOICES[args.choice]
    enabled = args.enable_local
    require(args.limit == len(members)*enabled and bool(args.tools))
    params = dict(question=question, enabled=enabled, choice=args.choice, limit=args.limit,
                  hostNet=os.stat("/proc/self/ns/net").st_ino)
    cmd = ["/usr/bin/bwrap", "--die-with-parent", "--unshare-all", "--new-session", "--clearenv",
           "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
           "--tmpfs", "/tmp", "--tmpfs", "/home", "--dir", "/home/work", "--dev", "/dev", "--proc", "/proc",
           "--chdir", "/home/work", "--setenv", "HOME", "/home/work", "--setenv", "PATH", "/usr/bin"]
    fds = []
    for path, target, size, pin in zip(args.tools, ("/bin/opencode", "/bin/codex", "/runtime.tgz"),
            (215845040, 317412152, 24831642), (PIN, codex.PIN, codex.RUNTIME), strict=True):
        if target == "/runtime.tgz" and (not enabled or "codex" not in members):
            continue
        stream = _file(stack, path)
        codex.check_file(stream, size, pin)
        fds.append(stream.fileno())
        cmd += ["--ro-bind-fd", str(stream.fileno()), target]
    for path, member, target, fingerprint in (
        (args.engine, MEMBER, "/weights", assets.FINGERPRINT),
        (args.alternate, "codex", "/coder", assets.CODER_FINGERPRINT),
    ):
        if not enabled or member not in members:
            require(path is None)
            continue
        require(path and path.is_absolute() and path.resolve(strict=True) == path
                and assets.verify(path)["fingerprint"] == fingerprint)
        fd = os.open(path, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        stack.callback(os.close, fd)
        require(os.path.samestat(os.fstat(fd), path.stat()) and assets.verify(path)["fingerprint"] == fingerprint)
        fds.append(fd)
        cmd += ["--ro-bind-fd", str(fd), target]
    for source in MOUNTS + EXTRA:
        cmd += ["--ro-bind", str(REPO/source), "/kit/"+source]
    cmd += ["/usr/bin/python3", "-IB", "-c",
            "import sys,json;sys.path.insert(0,'/kit/backend');from stage_e.crewvela_pair import run;"
            "print(json.dumps(run(json.load(sys.stdin)),ensure_ascii=False))"]
    if args.out:
        require(args.out.is_absolute() and args.out.resolve() == args.out and not args.out.is_relative_to(REPO)
                and not any(args.out.is_relative_to(p) for p in (args.engine,args.alternate) if p))
        args.out.mkdir(mode=0o700)
    # bwrap kills the namespace if this worker is stopped. Also stop the
    # worker itself if the V9 process disappears during a long inference.
    def authorized():
        return args.worker is None or args.worker == os.getppid()
    require(authorized())
    with subprocess.Popen(cmd, cwd="/", env={"PATH":"/usr/bin"}, pass_fds=tuple(fds), stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
        deadline = monotonic() + 900
        payload = json.dumps(params).encode()
        try:
            while authorized() and monotonic() < deadline:
                try:
                    raw, _ = child.communicate(payload, timeout=1)
                    require(child.returncode == 0 and 0 < len(raw) <= 262144 and authorized())
                    return raw
                except subprocess.TimeoutExpired:
                    payload = None
            raise ValueError("owner or deadline expired")
        finally:
            if child.poll() is None:
                child.kill()


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        sys.exit("请用 python3 -IB scripts/zhan_crewvela_pair.py 运行。")
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(PATH="/usr/bin", HOME="/home/work")
    sys.path[:0] = [str(REPO/"backend"), str(REPO/"scripts")]
    from stage_e import crewvela_pair as pair
    from stage_e.legacy_source import _document, _sensitive
    from zhan_acp_local import _file, _question, _write
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--enable-local", action="store_true")
    action.add_argument("--denied", action="store_true")
    action.add_argument("--verify", action="store_true")
    parser.add_argument("--crew-local", dest="tools", nargs=3, type=Path, metavar=("OPENCODE", "CODEX", "LLAMA_TGZ"))
    parser.add_argument("--choice", choices=pair.CHOICES, default="group")
    parser.add_argument("--limit", type=int, choices=(0,1,2), default=0)
    parser.add_argument("--engine", type=Path)
    parser.add_argument("--alternate", type=Path)
    parser.add_argument("--question-file", type=Path, help="本人私有的单行中文文本，最多 80 字，不含空格")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--worker", type=int, metavar="PID", help="仅供绽在私有管道中使用")
    args = parser.parse_args()
    with ExitStack() as stack:
        if args.worker is not None:
            pair.require(args.worker == os.getppid() and not args.out and not args.question_file and not args.verify and not sys.stdin.isatty()
                         and not sys.stdout.isatty())
            question = sys.stdin.buffer.read(257).decode()
        else:
            pair.require(args.out and args.question_file)
            question = _question(stack, args.question_file)
        pair.require(not _sensitive(pair._question(question)))
        if args.verify:
            pair.require(not args.tools and not args.engine and not args.alternate and not args.limit)
            raw = _file(stack, args.out/"receipt.json", question=True).read(262145)
            pair.require(len(raw) <= 262144)
        else:
            raw = _execute(args, question, stack)
            if args.out:
                _write(args.out/"receipt.json", raw)
        receipt = _document(raw)
        public = pair.verify(receipt, question, args.choice, receipt["limit"] if args.verify else args.limit)
        if args.worker is not None:
            sys.stdout.buffer.write(raw)
            return
        for answer in public["answers"]:
            answer.pop("text", None)
        print(json.dumps(dict(consistent=True, receiptSha256=sha256(raw).hexdigest(), **public), ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, RecursionError, subprocess.TimeoutExpired) as error:
        sys.exit(f"本机群答已停止（{type(error).__name__}）。请核对隔离条件、版本、上限与原件，不要重复提交。")

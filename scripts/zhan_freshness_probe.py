"""核对本人私有目录中旧工作台的五份快照，每份至多 4 MiB。
请使用绝对路径。只读指定文件，不检查进程、写者身份或其他来源。
例如
  python3 -IB tools/zhan_freshness_probe.py --space-work /我的目录/work \\
    --data /我的目录/data --public /我的目录/public \\
    --output /我的目录/报告/freshness-live.json
结果可在「设备与存储」选入。报告目录须已存在，拒绝覆盖同名文件。
"""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import stat
import sys
import time

TOOLS = Path(__file__).resolve().parent
if TOOLS.name == "tools":
    sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOLS.parent / "backend"))
from orca.freshness_core import evaluate, project
from stage_e.legacy_source import MAX_SELECTION, _document, _sensitive, source_directory


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "参数错误，请用 --help 查看用法。\n")


def require(ok):
    if not ok:
        raise ValueError("无法安全核对")


def private(stack, path):
    require(path.is_absolute())
    info = source_directory(path).stat()
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    stack.callback(os.close, fd)
    require(os.path.samestat(info, os.fstat(fd)))
    return fd


def version(info):
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid()
            and info.st_mode & 0o400 and not info.st_mode & 0o022 and 0 < info.st_size <= MAX_SELECTION)
    return info.st_dev, info.st_ino, info.st_size, info.st_ctime_ns, info.st_mtime_ns


def read(parent, name, role):
    before = version(os.stat(name, dir_fd=parent, follow_symlinks=False))
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, "rb") as stream:
        require(version(os.fstat(fd)) == before)
        raw = stream.read(MAX_SELECTION + 1)
        require(len(raw) == before[2] and version(os.fstat(fd)) == before)
    doc = _document(raw)
    require(not _sensitive(doc))
    return project(role, doc), before


def run(args):
    output = args.output
    require(TOOLS.name != "tools" or not output.is_relative_to(TOOLS.parent))
    require(output.name == "freshness-live.json")
    with ExitStack() as stack:
        roots = (args.space_work, args.space_work/"orca-trial", args.data, args.public, output.parent)
        work, trial, data, public, target = handles = [private(stack, path) for path in roots]
        require(not os.path.samestat(os.fstat(data), os.fstat(public)))
        sources = {"sessions": (trial, "sessions-live.json"), "feed": (work, "u05-space-feed.json"),
                   "mirror": (data, "sessions-live.json"), "snapshot": (data, "console-snapshot.json"),
                   "published": (public, "console-snapshot.json")}
        samples, versions = {}, {}
        for stage, (parent, name) in sources.items():
            samples[stage], versions[stage] = read(parent, name, stage)
        require(len({v[:2] for v in versions.values()}) == 5)
        for path, handle in zip(roots, handles):
            require(os.path.samestat(source_directory(path).stat(), os.fstat(handle)))
        for stage, (parent, name) in sources.items():
            require(version(os.stat(name, dir_fd=parent, follow_symlinks=False)) == versions[stage])
        report = evaluate(samples, time.time())
        payload = (json.dumps(report, allow_nan=False, separators=(",", ":")) + "\n").encode()
        fd = os.open(output.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=target)
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
        return report["level"]


def main():
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                    allow_abbrev=False)
    parser.add_argument("--space-work", type=Path, required=True,
                        help="含 orca-trial/sessions-live.json 和 u05-space-feed.json 的目录")
    parser.add_argument("--data", type=Path, required=True, help="含 sessions-live.json 和 console-snapshot.json 的目录")
    parser.add_argument("--public", type=Path, required=True, help="含已发布 console-snapshot.json 的本人私有目录")
    parser.add_argument("--output", type=Path, required=True, help="安装包外私有目录中的新文件 freshness-live.json")
    args = parser.parse_args()
    try:
        level = run(args)
    except FileExistsError:
        parser.exit(2, "报告已存在，请改用其他私有目录。没有覆盖原文件。\n")
    except (ValueError, OSError, RuntimeError, OverflowError):
        parser.exit(2, "核对失败。请将报告放在安装包外，检查五份 JSON、私有目录权限、文件大小及有无链接、敏感字段或写入冲突。\n")
    print("报告已生成。"+("发现异常。" if level == "alarm" else "")+"采集进程数量与身份未核对。")


if __name__ == "__main__":
    main()

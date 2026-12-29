"""Owner-selected, read-only interchange directory for the original console."""
import json
import os
from pathlib import Path
import stat

from verification.review_sources import checksum, directory, unique


class LegacyInvalid(ValueError):
    """Do not return a private path or raw content in an API error."""


_FILES = frozenset({
    "channel-tasks.json", "console-attention.json", "context-live.json", "queue.json",
    "realtime-search-live.json", "freshness-live.json", "watchdog-status.json", "quota-live.json", "cost-live.json",
    "snapshot-loop-live.json", "orca-evidence.json", "orca-replay.json",
    "orca-live.json", "sessions-live.json", "acp-live.json", "approvals.json", "crewvela-results.json",
})


def source_directory(path):
    try:
        return directory(path, private=True)
    except (OSError, ValueError, RuntimeError) as exc:
        raise LegacyInvalid("请选择本人独用、无链接的旧工作台快照目录。") from exc


def _invalid_number(_):
    raise LegacyInvalid("快照含非有限数字。")


def read_snapshot(root: Path, name: str, *, limit=4*1024*1024, sha256=None):
    """Only a known basename, resolved inside the same verified directory, may be read."""
    if name not in _FILES or type(limit) is not int or not 0 < limit <= 16*1024*1024:
        raise LegacyInvalid("未开放此类快照。")
    try:
        target = source_directory(root)
        folder = os.open(target, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
        try:
            parent = os.fstat(folder)
            if parent.st_uid != os.getuid() or parent.st_mode & 0o077:
                raise LegacyInvalid()
            try:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            except FileNotFoundError:
                return None
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                        or info.st_size > limit or info.st_mode & 0o022):
                    raise LegacyInvalid()
                raw = stream.read(limit + 1)
                if len(raw) != info.st_size or os.fstat(fd).st_ctime_ns != info.st_ctime_ns:
                    raise LegacyInvalid()
        finally:
            os.close(folder)
        if (name in ("orca-evidence.json","orca-replay.json") or sha256 is not None) and checksum(raw) != sha256:
            raise LegacyInvalid()
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=_invalid_number)
        if type(doc) is not dict:
            raise LegacyInvalid()
        # No ill-formed Unicode or non-finite numbers in downstream JSON projections.
        json.dumps(doc, ensure_ascii=False, allow_nan=False).encode()
        return doc
    except (ValueError, OSError, OverflowError, RecursionError) as exc:
        raise LegacyInvalid("无法读取这份快照，请核对内容与文件权限。") from exc

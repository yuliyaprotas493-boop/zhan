"""Owner-selected, read-only directory or in-memory files from the original console."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat

from verification.review_sources import checksum, digest, directory, unique


class LegacyInvalid(ValueError):
    """Do not return a private path or raw content in an API error."""


_FILES = frozenset({
    "channel-tasks.json", "console-attention.json", "context-live.json", "queue.json",
    "realtime-search-live.json", "freshness-live.json", "watchdog-status.json", "quota-live.json", "cost-live.json",
    "snapshot-loop-live.json", "orca-evidence.json", "orca-replay.json",
    "orca-live.json", "sessions-live.json", "acp-live.json", "approvals.json", "crewvela-results.json",
})
_PINNED = frozenset({"orca-evidence.json", "orca-replay.json"})
SELECTABLE = _FILES - _PINNED
MAX_SELECTION = 4 * 1024 * 1024
_PRIVATE = re.compile(
    r"-----BEGIN [\w ]*PRIVATE KEY-----|\b(?:sk-|gh[pousr]_|github_pat_|xox[abprs]-)[\w-]{12,}"
    r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bBearer\s+\S+|\beyJ[\w-]{8,}\.[\w-]+\.[\w-]+"
    r"|(?:password|passwd|api[_-]?key|access[_-]?token|secret|cookie|authorization)"
    r"""["']?\s*[:=]\s*\S+""", re.I)
_CREDENTIAL = re.compile(
    r"(?:apiKey|password|passwd|authorization|cookie|credentials?|privateKey|clientSecret|secret"
    r"|token|accessToken|refreshToken|sessionToken|idToken|authToken|sessionKey|密钥|密码|凭据|令牌)", re.I)


def source_directory(path):
    try:
        return directory(path, private=True)
    except (OSError, ValueError, RuntimeError) as exc:
        raise LegacyInvalid("请选择本人独用、无链接的旧工作台快照目录。") from exc


def _invalid_number(_):
    raise LegacyInvalid("快照含非有限数字。")


def _document(raw):
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=_invalid_number)
    if type(doc) is not dict:
        raise LegacyInvalid()
    # No ill-formed Unicode or non-finite numbers in downstream JSON projections.
    json.dumps(doc, ensure_ascii=False, allow_nan=False).encode()
    return doc


def _sensitive(value):
    if type(value) is dict:
        return any((_CREDENTIAL.fullmatch(re.sub(r"[-_ ]","",key)) and item not in (None,""))
                   or _PRIVATE.search(key) or _sensitive(item) for key,item in value.items())
    if type(value) is list:
        return any(_sensitive(item) for item in value)
    return type(value) is str and _PRIVATE.search(value)


@dataclass(frozen=True, eq=False, repr=False)
class Selection:
    """An immutable mount. Equal bytes share a digest, never a mount identity."""
    __slots__ = ("_entries","stamp","__weakref__")
    _entries: tuple
    stamp: str

    def __init__(self, files):
        if (type(files) is not dict or not files or not files.keys() <= SELECTABLE
                or not all(type(raw) is bytes for raw in files.values())
                or sum(map(len,files.values())) > MAX_SELECTION):
            raise LegacyInvalid()
        try:
            entries = []
            for name, raw in sorted(files.items()):
                if _sensitive(_document(raw)):
                    raise LegacyInvalid()
                entries.append((name, raw, checksum(raw)))
        except (ValueError, OverflowError, RecursionError):
            raise LegacyInvalid("请核对快照格式并移除凭据。") from None
        object.__setattr__(self, "_entries", tuple(entries))
        object.__setattr__(self, "stamp", digest(["v9-selection/v1", self.manifest()]))

    def manifest(self):
        return [dict(name=name, size=len(raw), sha256=sha) for name,raw,sha in self._entries]

    def fingerprint(self, name):
        return next((sha for key,_,sha in self._entries if key == name), None)


def read_snapshot(root: Path | Selection, name: str, *, limit=4*1024*1024, sha256=None):
    """Only a known basename, resolved inside the same verified directory, may be read."""
    if name not in _FILES or type(limit) is not int or not 0 < limit <= 16*1024*1024:
        raise LegacyInvalid("未开放此类快照。")
    if type(root) is Selection:
        for key,raw,sha in root._entries:
            if key == name:
                if name not in SELECTABLE or len(raw)>limit or sha256 is not None and sha!=sha256:
                    raise LegacyInvalid("请选择与核对范围一致的快照。")
                return _document(raw)
        return None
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
        if (name in _PINNED or sha256 is not None) and checksum(raw) != sha256:
            raise LegacyInvalid()
        return _document(raw)
    except (ValueError, OSError, OverflowError, RecursionError) as exc:
        raise LegacyInvalid("无法读取这份快照，请核对内容与文件权限。") from exc

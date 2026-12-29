"""Reproducible before/after text bundle. Evidence and delivery authority belong to the caller."""
from hashlib import sha256
from io import BytesIO
import re
import unicodedata
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from batch2_protocol import Refusal
from .project_sources import MAX_TEXT, safe_path


_LIMIT = 9 * 1024 * 1024
_DEVICE = re.compile(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|CLOCK\$|(?:COM|LPT)[0-9]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_GUIDE = """如何试用这次修改

试用版本  {trial}

1. 先备份原项目，另建一份与提交时版本相同的独立副本。包里只含改动过的文件，未改文件仍需保留。
2. 用本机的 SHA-256 校验工具核对下方清单。副本中每个待替换文件也必须与“修改前”的摘要一致。任何一项不符或缺失都请先停下。
3. 按原来的相对路径，把“修改后”里的文件复制到独立副本中。确认副本里的摘要与“修改后”一致，再按项目原有方法试用。
4. 如需撤回，先另外保存试用期间的新改动，再按原路径用“修改前”的文件恢复副本，重新核对摘要。也可以丢弃试用副本，从备份重新开始。

文件 SHA-256

"""


def _require(ok):
    if not ok:
        raise Refusal("INVALID_CHANGE_ARCHIVE")


def _path(path, seen):
    _require(type(path) is str)
    try:
        safe_path(path)
        normalized = unicodedata.normalize("NFKC", path)
        safe_path(normalized.casefold())
    except Refusal:
        raise Refusal("INVALID_CHANGE_ARCHIVE") from None
    _require(not any(unicodedata.category(c) in ("Cf", "Cs") for c in path))
    _require(len(path.encode("utf-16-le")) <= 240 * 2)
    parts = path.split("/")
    folded = normalized.split("/")
    _require(len(parts) == len(folded))
    prefix = ()
    for i, (part, name) in enumerate(zip(parts, folded)):
        _require(len(part.encode()) <= 255 and name == name.strip() and not name.endswith("."))
        _require(not any(c in '<>:"\\|?*' for c in name))
        key = name.casefold().upper()
        stem = key.split(".", 1)[0].rstrip()
        _require(not _DEVICE.fullmatch(stem))
        # An explicit DOS short name could address another entry on Windows.
        _require(len(stem) > 8 or not re.search(r"~[0-9]+$", stem))
        # A parent must always be a directory with exactly the same original spelling.
        prefix += (key,)
        node = (part, i == len(parts) - 1)
        _require(seen.setdefault(prefix, node) == node)


def _validate(files, trial):
    _require(type(trial) is str and re.fullmatch("[a-f0-9]{64}", trial))
    _require(type(files) is dict and 1 <= len(files) <= 4)
    files = files.copy()
    seen, size = {}, 0
    for path, pair in files.items():
        _path(path, seen)
        _require(type(pair) is tuple and len(pair) == 2)
        for data in pair:
            _require(type(data) is bytes and len(data) <= MAX_TEXT)
            size += len(data)
            _require(size <= _LIMIT)
            try:
                _require(not _CONTROL.search(data.decode("utf-8")))
            except UnicodeDecodeError:
                raise Refusal("INVALID_CHANGE_ARCHIVE") from None
        _require(pair[0] != pair[1])
    return files


def _put(bundle, path, data):
    info = ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = 0o100600 << 16
    bundle.writestr(info, data, compress_type=ZIP_STORED)


def archive(files: dict[str, tuple[bytes, bytes]], trial: str) -> bytes:
    """Build only from the caller's verified in-memory versions. Never read the project."""
    files = _validate(files, trial)
    output = BytesIO()
    guide = [_GUIDE.format(trial=trial)]
    with ZipFile(output, "w", allowZip64=False) as bundle:
        for index, group in enumerate(("修改前", "修改后")):
            for path in sorted(files):
                name = f"{group}/{path}"
                data = files[path][index]
                _put(bundle, name, data)
                guide.append(f"{sha256(data).hexdigest()}  {name}\n")
        _put(bundle, "如何试用.txt", "".join(guide).encode())
    return output.getvalue()

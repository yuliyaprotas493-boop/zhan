"""One bounded, path-free exchange with the installed literal editor.

The caller supplies a trusted executable and an admitted pair of terms. No
project file is opened here. Grammar, JSON semantics and the independent
decision about the tested version belong to the other ends of the workflow.
"""
import os
from pathlib import Path
import selectors
import struct
import subprocess
from time import monotonic
import unicodedata

from batch2_protocol import Refusal
from .change_archive import _path
from .project_sources import MAX_TEXT


_TOTAL = 4 * 1024 * 1024
_TIMEOUT = 10
_U32 = struct.Struct(">I")
_SUFFIXES = (".txt", ".md", ".markdown", ".rst", ".json")


def _term(text):
    if (type(text) is not str or not 1 <= len(text) <= 96 or text.strip() != text
            or any(c in '"“”「」\\' or unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp")
                   for c in text)):
        raise ValueError("请核对要替换的两个词。")
    return text.encode()


def _exchange(binary, request, limit):
    # The editor consumes stdin through EOF before writing anything. Bound
    # both phases, including a faulty program that never reads or never exits.
    deadline = monotonic() + _TIMEOUT

    def remaining():
        timeout = deadline - monotonic()
        if timeout <= 0:
            raise TimeoutError
        return timeout

    reply = bytearray()
    with selectors.DefaultSelector() as ready, subprocess.Popen(
        [binary.absolute()], cwd="/", env={}, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
    ) as child:
        try:
            pending = memoryview(request)
            os.set_blocking(child.stdin.fileno(), False)
            ready.register(child.stdin, selectors.EVENT_WRITE)
            while pending:
                if not ready.select(remaining()):
                    raise TimeoutError
                pending = pending[os.write(child.stdin.fileno(), pending[:65536]):]
            ready.unregister(child.stdin)
            child.stdin.close()
            ready.register(child.stdout, selectors.EVENT_READ)
            while ready.select(remaining()):
                chunk = os.read(child.stdout.fileno(), min(65536, limit + 1 - len(reply)))
                if not chunk:
                    break
                reply.extend(chunk)
                if len(reply) > limit:
                    raise ValueError
            else:
                raise TimeoutError
            if child.wait(timeout=remaining()) != 0 or len(reply) != limit:
                raise ValueError
            return reply
        finally:
            if child.poll() is None:
                child.kill()


def revise(binary: Path, before: str, after: str, originals: dict[str, bytes]) -> dict[str, bytes]:
    """Return the full batch from Rust, or raise ValueError without publishing any part."""
    old, new = _term(before), _term(after)
    if old == new or type(originals) is not dict or not 1 <= len(originals) <= 99:
        raise ValueError("请使用两个不同的词和 1 至 99 份文件。")
    files = originals.copy()
    seen = {}
    count = _U32.pack(len(files))
    parts = [b"ZTE1", count, _U32.pack(len(old)), old, _U32.pack(len(new)), new]
    sizes = {}
    source_total = result_total = matches = changed = 0
    for name, data in files.items():
        try:
            _path(name, seen)
        except Refusal:
            raise ValueError("文件名或目录不符合要求。") from None
        if not name.lower().endswith(_SUFFIXES):
            raise ValueError("文件类型不在文字修订范围内。")
        if type(data) is not bytes or len(data) > MAX_TEXT or source_total + len(data) > _TOTAL:
            raise ValueError("请核对原件的格式和大小。")
        source_total += len(data)
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("原件须为 UTF-8 文本。") from None
        if b"\0" in data or b"\r" in data.replace(b"\r\n", b""):
            raise ValueError("文本不能含空字节，换行应为 LF 或 CRLF。")
        hits = data.count(old)
        matches += hits
        changed += bool(hits)
        size = len(data) + hits * (len(new) - len(old))
        result_total += size
        if matches > 4096 or changed > 4:
            raise ValueError("每次最多修改 4 份文件、替换 4096 处。")
        if size > MAX_TEXT or result_total > _TOTAL:
            raise ValueError("修订后单份不得超过 2 MiB，合计不得超过 4 MiB。")
        sizes[name] = size
        parts.extend((_U32.pack(len(data)), data))
    if not matches:
        raise ValueError("原件中没有找到原词。")

    try:
        if not isinstance(binary, Path) or binary.is_symlink() or not binary.is_file():
            raise ValueError
        expected = 8 + 4 * len(files) + result_total
        reply = _exchange(binary, b"".join(parts), expected)
        if reply[:8] != b"ZTR1" + count:
            raise ValueError
        result = {}
        pos = 8
        for name, size in sizes.items():
            if _U32.unpack_from(reply, pos)[0] != size:
                raise ValueError
            pos += 4
            value = bytes(memoryview(reply)[pos:pos + size])
            # A valid frame of the right size could still be out of order.
            if value != files[name].replace(old, new):
                raise ValueError
            result[name] = value
            pos += size
        return result
    except (OSError, subprocess.SubprocessError, ValueError, struct.error):
        raise ValueError("本机文字修订未能完整交回，未采用任何改动。") from None

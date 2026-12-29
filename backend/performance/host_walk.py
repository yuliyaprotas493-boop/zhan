"""Stateless POSIX host readers. No dependency on the worker scan or its metadata.

Keep all four host walks: revision before/after the functional and safety checks,
plus separate base and candidate inventories for the original safety gate.
Only use on private trees without concurrent writers while each walk is active.
"""
import hashlib
import os
from operator import attrgetter
from pathlib import Path
import stat

from miniswe_adapter.host_acceptance import SKIP_PARTS
from stage_e.evidence_progress import _REVISION_SKIP


def _regulars(root, excluded, *, ordered):
    def children(path):
        with os.scandir(path) as items:
            return iter(sorted(items, key=attrgetter("name")) if ordered else list(items))

    stack = [("", children(root))]
    while stack:
        prefix, entries = stack[-1]
        for entry in entries:
            name = entry.name
            if name in excluded:
                continue
            key = prefix + name
            if entry.is_dir(follow_symlinks=False):
                stack.append((key + "/", children(entry.path)))
                break
            if name.endswith((".pyc", ".pyo")) and Path(name).suffix in (".pyc", ".pyo"):
                continue
            if entry.is_file(follow_symlinks=False):
                yield key, entry.path
        else:
            stack.pop()


def inventory(root):
    """Return fresh actual paths. The original gate still compares raw bytes."""
    return {key: Path(full) for key, full in _regulars(root, SKIP_PARTS, ordered=False)}


def _hash_file(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        s = os.fstat(fd)
        if not stat.S_ISREG(s.st_mode):
            raise ValueError("host revision requires regular files")
        h = hashlib.sha256()
        remaining = s.st_size
        while remaining:
            data = os.read(fd, min(remaining, 256 * 1024))
            if not data:
                raise OSError("short revision read")
            h.update(data)
            remaining -= len(data)
        if os.read(fd, 1):
            raise OSError("revision file grew")
        return h.digest(), s.st_size
    finally:
        os.close(fd)


def revision(root):
    """Same component order, exclusions and preimage as the original revision."""
    digest = hashlib.sha256()
    for key, path in _regulars(root, _REVISION_SKIP, ordered=True):
        file_digest, _ = _hash_file(path)
        digest.update(key.encode() + b"\0" + file_digest)
    return "cr-" + digest.hexdigest()[:20]

"""Canonical local material names and bounded reads beneath the approved root."""
from hashlib import sha256
import os
import stat

from batch2_protocol import Refusal

MAX_TEXT = 2 * 1024 * 1024
MAX_BINARY = 24 * 1024 * 1024


def safe_path(name):
    if (not isinstance(name, str) or not name or len(name) > 240 or "\\" in name
            or "__GOALID__" in name or any(ord(c) < 32 or 127 <= ord(c) <= 159 or c in "\u2028\u2029" for c in name)
            or any(not p or p.startswith(".") or p in ("target", "node_modules", "__pycache__")
                   for p in name.split("/")) or name.endswith((".pyc", ".pyo"))):
        raise Refusal("INVALID_PATH")
    return name


def read_source(root, descriptor, limit):
    """Open beneath a pinned host directory, without following any indirect file."""
    path = safe_path(descriptor["path"])
    directory = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open(root, directory)
    try:
        parts = path.split("/")
        for part in parts[:-1]:
            child = os.open(part, directory, dir_fd=fd)
            os.close(fd)
            fd = child
        src = os.open(parts[-1], os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
    finally:
        os.close(fd)
    with os.fdopen(src, "rb") as stream:
        info = os.fstat(src)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise Refusal("INVALID_SOURCE")
        data = stream.read(limit + 1)
    if len(data) != info.st_size or sha256(data).hexdigest() != descriptor["sha256"]:
        raise Refusal("SOURCE_CHANGED")
    return data

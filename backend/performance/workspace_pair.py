"""One bounded read stream into two independent new trees, for static POSIX inputs.

Require host-owned, disjoint, quiescent local directories without mount aliases.
No links are followed. On error discard only roots created by this invocation.
"""
import os
from pathlib import Path
import shutil
import stat


def _stamp(s):
    return s.st_dev, s.st_ino, s.st_size, s.st_mode, s.st_mtime_ns, s.st_ctime_ns


def _write(fd, data):
    while data:
        n = os.write(fd, data)
        if n <= 0:
            raise OSError("short destination write")
        if n == len(data):
            return
        data = memoryview(data)[n:]


def _kernel(src, a, b, size):
    # Keep the independent inodes. Two kernel transfers, no userspace buffer.
    for fd in (a, b):
        offset = 0
        while offset < size:
            n = os.sendfile(fd, src, offset, min(size - offset, 16 * 1024 * 1024))
            if not n:
                raise OSError("truncated kernel transfer")
            offset += n
    if os.pread(src, 1, size):
        raise OSError("source grew during kernel transfer")


def _file(entry, left, right, before, kernel):
    src = os.open(entry.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if _stamp(os.fstat(src)) != _stamp(before):
            raise RuntimeError("source identity changed")
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
        a = os.open(left, flags, 0o600)
        try:
            b = os.open(right, flags, 0o600)
            try:
                if kernel:
                    _kernel(src, a, b, before.st_size)
                else:
                    remaining = before.st_size
                    while remaining:
                        buf = os.read(src, min(remaining, 256 * 1024))
                        if not buf:
                            raise OSError("truncated source")
                        _write(a, buf)
                        _write(b, buf)
                        remaining -= len(buf)
                    if os.read(src, 1):
                        raise OSError("source grew during copy")
            finally:
                os.close(b)
        finally:
            os.close(a)
    finally:
        os.close(src)
    for dest in (left, right):
        shutil.copystat(entry, dest)
    if _stamp(os.stat(entry.path, follow_symlinks=False)) != _stamp(before):
        raise RuntimeError("source changed during copy")


def _tree(source, base, candidate, ignore, metrics, kernel_threshold):
    before = os.stat(source, follow_symlinks=False)
    if not stat.S_ISDIR(before.st_mode):
        raise ValueError("source must be an ordinary directory")
    with os.scandir(source) as entries:
        children = list(entries)
    skipped = ignore(source, [e.name for e in children])
    metrics["directories"] += 1
    for entry in children:
        if entry.name in skipped:
            continue
        left, right = os.path.join(base, entry.name), os.path.join(candidate, entry.name)
        s = entry.stat(follow_symlinks=False)
        if stat.S_ISDIR(s.st_mode):
            os.mkdir(left, 0o700)
            os.mkdir(right, 0o700)
            _tree(entry.path, left, right, ignore, metrics, kernel_threshold)
        elif stat.S_ISREG(s.st_mode):
            kernel = kernel_threshold is not None and s.st_size >= kernel_threshold
            _file(entry, left, right, s, kernel)
            metrics["files"] += 1
            metrics["source_bytes"] += s.st_size * (2 if kernel else 1)
        else:
            raise ValueError("link or special file in source")
    shutil.copystat(source, base)
    shutil.copystat(source, candidate)
    if _stamp(os.stat(source, follow_symlinks=False)) != _stamp(before):
        raise RuntimeError("directory changed during copy")


def copy_pair(source, base, candidate, *, ignore, kernel_threshold=None):
    """Both targets must be missing siblings. Publish only after successful return."""
    if os.name != "posix":
        raise NotImplementedError("requires POSIX")
    source, base, candidate = map(Path, (source, base, candidate))
    parent = base.parent.resolve(strict=True)
    if (candidate.parent.resolve(strict=True) != parent or base.name == candidate.name
            or parent.is_relative_to(source.resolve(strict=True))
            or source.is_symlink() or not source.is_dir()):
        raise ValueError("unsafe copy layout")
    metrics = dict(directories=0, files=0, source_bytes=0)
    made = []
    try:
        for root in (base, candidate):
            root.mkdir(mode=0o700)
            made.append(root)
        _tree(os.fspath(source), os.fspath(base), os.fspath(candidate), ignore, metrics, kernel_threshold)
        return metrics
    except BaseException:
        # Completed subdirectories can already have source read-only modes.
        # Restore write access only inside our new, unpublished private trees.
        for root in reversed(made):
            os.chmod(root, 0o700)
            for parent, dirs, _ in os.walk(root):
                for child in dirs:
                    os.chmod(os.path.join(parent, child), 0o700)
            shutil.rmtree(root)
        raise

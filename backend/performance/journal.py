"""Offline experiment for an exclusive host writer on Linux.

Only for a private, flat, stable tree of single-link regular files, with
quiescent checkpoints. The host must bracket *all* writes. No mmap, external
aliases, mounts, untrusted workers, or network filesystems. Never use worker
declarations as the journal. inotify is a second signal, not proof of ownership.
The observer has no write capability. A gap retires it for the entire session.
"""
import ctypes
import os
import stat
import struct
import sys
from contextlib import contextmanager
from pathlib import Path

from stage_g.artifacts import SKIP, diff_trees, sha256_bytes, tree_hashes
from stage_g.scan import CandidateScans


_MODIFY = 0x02
_CLOSE_WRITE = 0x08
# Also listen for attributes, moves, creation, deletion, self-move and self-delete.
_WATCH = 0x0FCE | 0x01000000 | 0x02000000  # IN_ONLYDIR | IN_DONT_FOLLOW
_HEADER = struct.Struct("=iIII")


def _watch(root):
    if sys.platform != "linux":
        raise OSError("inotify unavailable")
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        init, add = libc.inotify_init1, libc.inotify_add_watch
    except AttributeError as exc:
        raise OSError("inotify unavailable") from exc
    fd = init(os.O_CLOEXEC | os.O_NONBLOCK)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "inotify_init1")
    try:
        wd = add(fd, os.fsencode(root), _WATCH)
        if wd < 0:
            raise OSError(ctypes.get_errno(), "inotify_add_watch")
        return fd, wd
    except BaseException:
        os.close(fd)
        raise


def _closed_files(fd, wd):
    modified, closed = set(), set()
    while True:
        try:
            buf = os.read(fd, 65536)
        except BlockingIOError:
            return closed if modified <= closed else None
        if not buf:
            return None
        pos = 0
        while pos < len(buf):
            if len(buf) - pos < _HEADER.size:
                return None
            watch, mask, _, length = _HEADER.unpack_from(buf, pos)
            pos += _HEADER.size
            if (watch != wd or mask not in (_MODIFY, _CLOSE_WRITE)
                    or not length or pos + length > len(buf) or buf[pos + length - 1]):
                return None  # overflow, invalidation, topology/attribute change, malformed
            name = os.fsdecode(buf[pos:pos + length].split(b"\0", 1)[0])
            (modified if mask == _MODIFY else closed).add(name)
            pos += length


class JournalScans:
    """Use as a context manager. Always call verify() before accepting a result."""

    def __init__(self, root: Path):
        self.root = root
        self._fd = None
        self._dirty = set()
        self._last = None
        self._writing = False
        self.fallback = None
        self.full_scans = 0

    def __enter__(self):
        if self._fd is not None or self._last is not None:
            raise RuntimeError("use a fresh observer")
        try:
            self._fd, self._wd = _watch(self.root)
            self._root_stamp = CandidateScans.stamp(self.root.lstat())
        except OSError:
            self._retire("watch unavailable")
        return self

    def _retire(self, reason):
        self.fallback = self.fallback or reason
        self._dirty.clear()
        self.close()

    def close(self):
        if self._fd is not None:
            fd, self._fd = self._fd, None
            os.close(fd)

    def __exit__(self, *exc):
        self.close()

    @contextmanager
    def writing(self, name):
        """Called by the trusted storage adapter, never by the task."""
        if self._writing:
            raise RuntimeError("overlapping writer")
        self._writing = True
        try:
            yield
            if self._fd is not None:
                self._dirty.add(name)
        except BaseException:
            self._retire("interrupted write")
            raise
        finally:
            self._writing = False

    def _consistent(self, expected):
        return (CandidateScans.stamp(self.root.lstat()) == self._root_stamp
                and _closed_files(self._fd, self._wd) == expected)

    def _digest(self, path, before):
        digest = sha256_bytes(path.read_bytes())
        if CandidateScans.stamp(before) != CandidateScans.stamp(path.lstat()):
            self._retire("unstable file")
            raise RuntimeError("candidate changed during scan")
        return digest

    def _initial(self):
        result = {}
        with os.scandir(self.root) as entries:
            for entry in sorted(entries, key=lambda e: e.name):
                name = entry.name
                s = os.stat(entry.path, follow_symlinks=False)
                if (not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or name in SKIP
                        or name.endswith((".pyc", ".pyo"))):
                    return None
                result[name] = self._digest(Path(entry.path), s)
        return result if self._consistent(set()) else None

    def _update(self):
        if not self._consistent(self._dirty):
            return None
        if not self._dirty:
            return self._last
        changed = {}
        for name in self._dirty:
            if name not in self._last:
                return None
            path = self.root / name
            s = path.lstat()
            if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
                return None
            changed[name] = self._digest(path, s)
        if not self._consistent(set()):
            return None
        self._last.update(changed)
        self._dirty.clear()
        return self._last

    def snapshot(self):
        if self._writing:
            raise RuntimeError("writer still active")
        if self._fd is not None:
            try:
                result = self._initial() if self._last is None else self._update()
            except OSError:
                result = None
            if result is not None:
                self._last = result
                return result.copy()
            self._retire("coverage lost")
        self.full_scans += 1
        self._last = tree_hashes(self.root)
        return self._last.copy()

    def snapshot_diff(self):
        """Next snapshot plus changes relative to the last internal checkpoint."""
        before = self._last
        if before is None:
            raise RuntimeError("no parent checkpoint")
        # On success _update commits in place. Save only the old touched values.
        # On fallback _last is replaced, so before still holds the full parent.
        old = {name: before.get(name) for name in self._dirty}
        current = self.snapshot()
        if self._fd is None:
            return current, diff_trees(before, current)
        modified = sorted(k for k, value in old.items() if current[k] != value)
        return current, {"added": [], "modified": modified, "deleted": []}

    def verify(self):
        if self._writing:
            raise RuntimeError("writer still active")
        self.close()
        current = tree_hashes(self.root)
        if self._last is not None and current != self._last:
            self._retire("verification mismatch")
            raise RuntimeError("candidate scan mismatch: discard incremental attribution")
        return current

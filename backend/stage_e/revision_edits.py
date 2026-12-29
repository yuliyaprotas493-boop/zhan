"""Collect literal edits from a complete, isolated copy. No execution or writes."""
from bisect import bisect_left
import os
from pathlib import Path
import stat
from typing import NamedTuple

from batch2_protocol import Refusal
from .change_archive import _LIMIT, _path
from .change_set import _check, _inventory, _text
from .project_sources import MAX_TEXT, read_source, safe_path


# Same material budget as DevelopmentQueue._materials. Unchanged bytes and
# all the changed pairs together bound memory even before checking the hashes.
_SOURCE_LIMIT = 4 * 1024 * 1024


class _Stamp(NamedTuple):
    mode: int
    size: int
    device: int
    inode: int
    modified: int
    changed: int


def _stamp(info):
    # Exclude access time. A read can update it without changing the source.
    return _Stamp(info.st_mode, info.st_size, info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns)


def _tree(files):
    tree, seen = {}, {}
    for path in files:
        _path(path, seen)
        parts = path.split("/")
        node = tree
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = None
    return tree


def _snapshot(root, tree, *, collect=False):
    """Only descend through approved names. A returned copy has no trusted hashes."""
    snapshot, contents = {}, {}
    remaining_bytes = _SOURCE_LIMIT + _LIMIT
    directory = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

    def visit(fd, expected, prefix):
        nonlocal remaining_bytes
        remaining = set(expected)
        with os.scandir(fd) as entries:
            for entry in entries:
                name = entry.name
                _check(name in remaining, "INVALID_REVISION_TREE")
                remaining.remove(name)
                path = prefix + name
                info = entry.stat(follow_symlinks=False)
                snapshot[path] = _stamp(info)
                if expected[name] is not None:
                    _check(stat.S_ISDIR(info.st_mode), "INVALID_DIRECTORY")
                    child = os.open(name, directory, dir_fd=fd)
                    try:
                        _check(_stamp(os.fstat(child)) == snapshot[path], "SOURCE_CHANGED")
                        visit(child, expected[name], path + "/")
                    finally:
                        os.close(child)
                    continue
                _check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                       and info.st_size <= MAX_TEXT, "INVALID_SOURCE")
                remaining_bytes -= info.st_size
                _check(remaining_bytes >= 0, "SOURCE_LIMIT")
                if collect:
                    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                    with os.fdopen(os.open(name, flags, dir_fd=fd), "rb") as stream:
                        _check(_stamp(os.fstat(stream.fileno())) == snapshot[path], "SOURCE_CHANGED")
                        raw = stream.read(MAX_TEXT + 1)
                    _check(len(raw) == info.st_size, "SOURCE_CHANGED")
                    contents[path] = raw
        _check(not remaining, "INVALID_REVISION_TREE")

    _check(root.absolute() == root.resolve(strict=True), "INVALID_DIRECTORY")
    fd = os.open(root, directory)
    try:
        snapshot[""] = _stamp(os.fstat(fd))
        visit(fd, tree, "")
    finally:
        os.close(fd)
    return snapshot, contents


def _edit(path, before, after):
    """The compiler emits one span per file. Retain only necessary unique context."""
    _check(before, "INVALID_SOURCE")
    safe_path("candidate/" + path)
    first = len(os.path.commonprefix((before, after)))
    tail = len(os.path.commonprefix((before[first:][::-1], after[first:][::-1])))
    last = len(before) - tail

    def unique(left, right):
        old = before[first-left:last+right]
        return bool(old) and before.find(old) == first-left and before.find(old, first-left+1) < 0

    left = right = 0
    if not unique(0, 0):
        # Uniqueness is monotone under extension. Even a file made of a single
        # repeated character needs only logarithmically many substring searches.
        radius = 1
        while not unique(min(first, radius), min(tail, radius)):
            radius *= 2
        left, right = min(first, radius), min(tail, radius)
        # Shrink in both directions. A trim that breaks uniqueness will
        # still fail after the opposite side has been trimmed.
        def trim(limit, test):
            if not limit or not test(limit - 1):
                return limit
            return bisect_left(range(limit), True, key=test)

        x = trim(left, lambda n: unique(n, right))
        y = trim(right, lambda n: unique(left, n))
        choices = [(x, trim(right, lambda n: unique(x, n))),
                   (trim(left, lambda n: unique(n, y)), y)]
        left, right = min(choices, key=sum)

    start, stop = first - left, last + right
    old, new = before[start:stop], after[start:stop+len(after)-len(before)]
    _check(unique(left, right) and before.replace(old, new, 1) == after, "AMBIGUOUS_EDIT")
    return dict(path=path, old=old, new=new)


def revision_edits(project: Path, inventory: list[dict], revision: Path) -> list[dict]:
    """Validate both complete trees, including unedited originals, before returning edits."""
    _check(isinstance(project, Path) and isinstance(revision, Path), "INVALID_DIRECTORY")
    files = _inventory(inventory)
    tree = _tree(files)
    try:
        _check(not project.samefile(revision), "INVALID_REVISION_TREE")
        baseline, _ = _snapshot(project, tree)
        _check(sum(baseline[p].size for p in files) <= _SOURCE_LIMIT, "SOURCE_LIMIT")
        candidate, data = _snapshot(revision, tree, collect=True)
        edits, size = [], 0
        for path in sorted(files):
            # The original can be read-only. Neither executable nor special
            # permission changes can be represented by a text replacement.
            _check((baseline[path].mode ^ candidate[path].mode) & 0o7111 == 0, "INVALID_SOURCE")
            raw = read_source(project, files[path], MAX_TEXT)
            result = data[path]
            before, after = raw.decode(), result.decode()
            _text(before)
            _text(after)
            if raw != result:
                size += len(raw) + len(result)
                _check(size <= _LIMIT and len(edits) < 4, "EDIT_LIMIT")
                edits.append(_edit(path, before, after))
        _check(edits, "UNCHANGED_EDIT")
        _check(_snapshot(project, tree)[0] == baseline and _snapshot(revision, tree)[0] == candidate,
               "SOURCE_CHANGED")
        return edits
    except (OSError, UnicodeError, RuntimeError, ValueError):
        raise Refusal("INVALID_SOURCE") from None

"""Stateless full recomputation for isolated POSIX Stage G measurements.

Only on quiescent private copies. Preserve distinct skip rules, component
order, raw bytes and link semantics. Never depend on the scanner's cache.
"""
import hashlib
import os
from operator import attrgetter
from pathlib import Path
import stat

from stage_e.evidence_progress import _REVISION_SKIP, candidate_revision
from stage_g.artifacts import SKIP, tree_hashes


def _walk(root, skip):
    def entries(directory):
        with os.scandir(directory) as stream:
            return iter(sorted(stream, key=attrgetter("name")))

    stack = [("", entries(root))]
    while stack:
        prefix, children = stack[-1]
        for entry in children:
            name = entry.name
            if name in skip:
                continue
            rel = prefix + name
            s = os.stat(entry.path, follow_symlinks=False)
            if stat.S_ISDIR(s.st_mode):
                stack.append((rel + "/", entries(entry.path)))
                break
            if name.endswith((".pyc", ".pyo")) and Path(name).suffix in (".pyc", ".pyo"):
                continue
            if stat.S_ISLNK(s.st_mode):
                yield rel, None
            elif stat.S_ISREG(s.st_mode):
                yield rel, Path(entry.path)
        else:
            stack.pop()


def fresh_hashes(root):
    if os.name != "posix" or not Path(root).is_dir():
        return tree_hashes(root)
    return {name: "symlink" if path is None else hashlib.sha256(path.read_bytes()).hexdigest()
            for name, path in _walk(root, SKIP)}


def fresh_revision(root):
    if os.name != "posix" or not Path(root).is_dir():
        return candidate_revision(root)
    digest = hashlib.sha256()
    for name, path in _walk(root, _REVISION_SKIP):
        if path is not None:
            digest.update(name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return "cr-" + digest.hexdigest()[:20]

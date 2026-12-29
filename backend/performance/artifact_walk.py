"""Full reread for scan.verify and review_material, isolated from the host reader."""
import hashlib
import os
from pathlib import Path

from stage_g.artifacts import SKIP


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def hashes(root):
    """Independent of CandidateScans and the host gate. Never retains a manifest."""
    pending = [("", os.fspath(root))]
    out = {}
    while pending:
        prefix, path = pending.pop()
        if path is None:
            out[prefix] = "symlink"
            continue
        if isinstance(path, os.DirEntry):
            out[prefix] = hashlib.sha256(_read(path.path)).hexdigest()
            continue
        with os.scandir(path) as stream:
            entries = sorted(stream, key=lambda e: e.name, reverse=True)
        for entry in entries:
            name = entry.name
            if name in SKIP:
                continue
            key = prefix + name
            if entry.is_dir(follow_symlinks=False):
                pending.append((key + "/", entry.path))
            elif name.endswith((".pyc", ".pyo")) and Path(name).suffix in (".pyc", ".pyo"):
                continue
            elif entry.is_symlink():
                pending.append((key, None))
            elif entry.is_file(follow_symlinks=False):
                pending.append((key, entry))
    return out

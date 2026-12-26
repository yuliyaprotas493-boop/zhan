"""Scoped candidate scans. Only enable reuse for controlled, quiescent local copies.

Each checkpoint enumerates ALL paths; never trust a worker's declared change list.
Metadata is a performance hint, not evidence for approval. Independently re-read
at the end. Leave untrusted, network and nonexclusive workspaces in full mode.
"""
import os
import stat
from operator import attrgetter
from pathlib import Path

from .artifacts import SKIP, sha256_bytes, tree_hashes


class CandidateScans:
    def __init__(self, root: Path, *, controlled=False):
        self.root = root
        self.controlled = controlled
        self.cache = {}
        self.last = None

    @staticmethod
    def stamp(s):
        return (s.st_dev, s.st_ino, s.st_size, s.st_mode, s.st_ctime_ns, s.st_mtime_ns)

    def snapshot(self):
        if not self.controlled:
            return tree_hashes(self.root)
        cache, out = {}, {}
        # Consume a stack of sorted directory iterators to preserve the
        # reference component order. Never recurse through directory links.
        # A directory called x.pyc may still contain included files.
        def children(directory):
            with os.scandir(directory) as entries:
                return iter(sorted(entries, key=attrgetter("name") if os.name == "posix"
                                   else lambda e: Path(e.name)))

        pending = [("", children(self.root))]
        while pending:
            prefix, entries = pending[-1]
            for entry in entries:
                leaf = entry.name
                if leaf in SKIP:
                    continue
                name = prefix + leaf
                s = os.stat(entry.path, follow_symlinks=False)
                if stat.S_ISDIR(s.st_mode):
                    pending.append((name + "/", children(entry.path)))
                    break
                elif leaf.endswith((".pyc", ".pyo")) and Path(leaf).suffix in (".pyc", ".pyo"):
                    continue
                elif stat.S_ISLNK(s.st_mode):
                    out[name] = "symlink"
                elif stat.S_ISREG(s.st_mode):
                    signature = self.stamp(s)
                    old = self.cache.get(name)
                    if old and old[0] == signature and s.st_nlink == 1 and old[2] == name:
                        # Share keys between retained checkpoints. The key lives
                        # only as long as its cache entry or a returned snapshot.
                        name = old[2]
                        cached = old
                    else:
                        path = Path(entry.path)
                        digest = sha256_bytes(path.read_bytes())
                        if signature != self.stamp(path.lstat()):
                            raise RuntimeError("candidate changed during scan")
                        cached = signature, digest, name
                    cache[name] = cached
                    out[name] = cached[1]
            else:
                pending.pop()
        self.cache = cache
        self.last = dict(out)
        return out

    def verify(self):
        current = tree_hashes(self.root)
        self.cache.clear()
        if self.last is not None and current != self.last:
            self.controlled = False
            raise RuntimeError("candidate scan mismatch: discard incremental attribution")
        return current


def review_material(base, candidate, required):
    from .artifacts import diff_trees
    changes = diff_trees(tree_hashes(base), tree_hashes(candidate))
    files = changes["modified"] + changes["added"]
    if required and (len(files) > 8 or changes["deleted"]):
        return changes, None
    diffs = []
    for rel in files[:8]:
        path = candidate / rel
        if path.is_symlink():
            if required:
                return changes, None
            continue
        try:
            body = path.read_text(encoding="utf-8", errors="replace")
            if required and (len(body) > 5000 or "\ufffd" in body):
                return changes, None
            diffs.append(f"--- {rel}\n" + body[:5000])
        except OSError:
            if required:
                return changes, None
    return changes, diffs

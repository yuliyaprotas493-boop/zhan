"""Scoped candidate scans. Only enable reuse for controlled, quiescent local copies.

Each checkpoint enumerates ALL paths; never trust a worker's declared change list.
Metadata is a performance hint, not evidence for approval. Independently re-read
at the end. Leave untrusted, network and nonexclusive workspaces in full mode.
"""
import stat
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
        for path in sorted(self.root.rglob("*")):
            rel = path.relative_to(self.root)
            if not SKIP.isdisjoint(rel.parts) or path.suffix in (".pyc", ".pyo"):
                continue
            name = rel.as_posix()
            s = path.lstat()
            if stat.S_ISLNK(s.st_mode):
                out[name] = "symlink"  # same semantics as the full reference
            elif stat.S_ISREG(s.st_mode):
                signature = self.stamp(s)
                old = self.cache.get(name)
                if old and old[0] == signature and s.st_nlink == 1:
                    digest = old[1]
                else:
                    digest = sha256_bytes(path.read_bytes())
                    if signature != self.stamp(path.lstat()):
                        raise RuntimeError("candidate changed during scan")
                cache[name] = signature, digest
                out[name] = digest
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

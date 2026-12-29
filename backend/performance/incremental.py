"""Host-only projections of a trusted immutable Pack. Never accept a partial tree."""
from pathlib import PurePosixPath

from .pack import LIMIT, Pack, _key


def project(pack, pin, *, reads=None, writes=(), changes=None):
    """Select exact files plus parents or produce a complete replacement generation.

    The host supplies byte deltas only for authorized existing regular files.
    No untrusted directory is walked. File metadata is preserved intentionally.
    """
    if pin != pack.key or _key(pack.meta, pack.contents) != pin:
        raise ValueError("generation mismatch")
    files = {path for path, idx, *_ in pack.meta if idx is not None}
    selected = files if reads is None else frozenset(reads)
    allowed = frozenset(writes)
    updates = {} if changes is None else dict(changes)
    if not (selected <= files and updates.keys() <= allowed <= files):
        raise ValueError("outside pinned scope")
    if reads is not None and (not selected or updates):
        raise ValueError("cannot update a projection")
    keep = set(selected)
    if reads is not None:
        for rel in selected:
            keep.update(map(str, PurePosixPath(rel).parents))
    meta, contents, ids = [], [], {}
    total = 0
    for path, idx, *attrs in pack.meta:
        if reads is not None and path not in keep:
            continue
        if idx is not None:
            blob = updates.get(path, pack.contents[idx])
            if type(blob) is not bytes or len(blob) + total > LIMIT:
                raise ValueError("invalid or oversized generation")
            total += len(blob)
            if blob not in ids:
                ids[blob] = len(contents)
                contents.append(blob)
            idx = ids[blob]
        meta.append((path, idx, *attrs))
    meta, contents = tuple(meta), tuple(contents)
    return Pack(meta, contents, _key(meta, contents))

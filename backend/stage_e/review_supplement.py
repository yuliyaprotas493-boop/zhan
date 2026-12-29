"""One independently requested evidence supplement. No work or signing authority."""
from hashlib import sha256
import os
import stat
import json

from batch2_protocol import Refusal
from .project_jobs import MAX_BINARY, read_source, duplicate_groups

DOMAIN = b"zhan.return.byte-proof.v1\n"


def _signature(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != 64:
            raise Refusal("INVALID_RETURN")
        return stream.read(65)


def supplement(host, request, original):
    from .local_review import _verified
    from .local_project import _publish
    folder = host.root / "review-requests"
    if folder.is_symlink():
        raise Refusal("INVALID_REVIEW_DIRECTORY")
    parent = sha256(original).hexdigest()
    path = host.root / ("returned-" + parent + ".json")
    incoming = _signature(folder / (parent + ".return.sig"))
    if path.is_symlink():
        raise Refusal("INVALID_RETURN")
    if path.exists():
        pinned = bytes.fromhex(json.loads(path.read_bytes()))
        if incoming is not None and incoming != pinned:
            raise Refusal("CHANGED_RETURN")
        incoming = pinned
    if incoming is None:
        return original
    if not _verified(host, DOMAIN + original, incoming):
        raise Refusal("UNAUTHENTICATED_RETURN")
    if read_source(folder, dict(path=parent+".json", sha256=parent), len(original)) != original:
        raise Refusal("CHANGED_REVIEW_REQUEST")
    if not path.exists():
        _publish(path, incoming.hex())
    plan = host.plan(request["plan_ref"])
    items = plan["inventory"]
    by_path = {item["path"]: item for item in items}
    proof = []
    for paths in duplicate_groups(items):
        first = read_source(host.project, by_path[paths[0]], MAX_BINARY)
        if not all(read_source(host.project, by_path[name], MAX_BINARY) == first for name in paths[1:]):
            raise Refusal("DUPLICATE_BYTES_DIFFER")
        proof.append(dict(paths=paths, bytesPerFile=len(first), identical=True))
        del first
    revised = dict(request, supplement=dict(parent=parent, reason="byte-proof", round=1,
                                            returnSignature=incoming.hex(), groups=proof))
    payload = json.dumps(revised, sort_keys=True, ensure_ascii=False, indent=2).encode() + b"\n"
    # A second authentic return requires a new decision, never a retry loop.
    second = _signature(folder / (sha256(payload).hexdigest() + ".return.sig"))
    if second is not None and _verified(host, DOMAIN + payload, second):
        raise Refusal("SUPPLEMENT_LIMIT")
    return payload

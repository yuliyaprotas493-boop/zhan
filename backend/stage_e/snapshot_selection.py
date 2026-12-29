"""Session-only, owner-approved snapshot exchange. No path input or persistent storage."""
from base64 import b64decode, b64encode
from contextlib import nullcontext
from secrets import token_hex

from batch2_protocol import Refusal
from verification.review_sources import HEX, checksum, digest
from . import source_watch
from .dialogue_store import check, Conflict
from .legacy_source import MAX_SELECTION, SELECTABLE, Selection


_INVALID = "请选择合计不超过 4 MiB 的原始 JSON 快照，并移除凭据。"
_STALE = "快照来源已有变化，请重新核对。"


def _decode(rows):
    check(type(rows) is list and 1 <= len(rows) <= len(SELECTABLE), _INVALID)
    files = {}
    remaining = MAX_SELECTION
    try:
        for row in rows:
            check(type(row) is dict and set(row) == {"name","size","sha256","data"}, _INVALID)
            name, size, data = row["name"], row["size"], row["data"]
            check(type(name) is str and name in SELECTABLE and name not in files and
                  type(size) is int and 0 < size <= remaining and type(data) is str and
                  len(data) == 4*((size+2)//3) and type(row["sha256"]) is str, _INVALID)
            raw = b64decode(data, validate=True)
            check(len(raw) == size and checksum(raw) == row["sha256"] and
                  b64encode(raw).decode("ascii") == data, _INVALID)
            remaining -= size
            files[name] = raw
        return Selection(files)
    except ValueError:
        raise Conflict(_INVALID) from None


def _owner(service):
    host = service.host
    if getattr(host,"personal_space",False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    book = service.check()
    wb = host.workbench
    if (host is not service.host or getattr(host,"dialogue",service) is not service or
            book is not host.deliberations or book.host is not host or wb.project_host is not host or
            getattr(host,"personal_space",False) is not True):
        raise Refusal("DISCUSSION_GRANT_REVOKED")
    return host, wb, book, book.binding


def _confirm(service, owner, source):
    host, wb, book, binding = _owner(service)
    for witness in (owner, getattr(service,"_snapshot_owner",owner)):
        if (host is not witness[0] or wb is not witness[1] or book is not witness[2]
                or binding != witness[3]):
            raise Refusal("DISCUSSION_GRANT_REVOKED")
    check(getattr(wb,"legacy_source",None) is source, _STALE)


def _view(service, source):
    selected = type(source) is Selection
    mode = "none" if source is None else "selected" if selected else "folder"
    # A mount revision is separate from its content hash. Disconnecting and
    # reselecting identical files must not validate an old browser's request.
    stamp = digest([service._snapshot_epoch, mode, source.stamp if selected else None])
    return dict(version=1, actionAllowed=False, liveDispatch=False, mode=mode, stamp=stamp,
                files=source.manifest() if selected else [], allowed=sorted(SELECTABLE))


def _stop(watch):
    if watch:
        watch.cancel()
        watch._reset()
        return watch.worker


def handle(service, body):
    owner = _owner(service)
    wb = owner[1]
    source = getattr(wb,"legacy_source",None)
    if body is not None:
        check(source is None or type(source) is Selection, "启动时指定的快照目录只能在启动时更改。")
        check(type(body) is dict and type(body.get("expected")) is str and HEX.fullmatch(body["expected"])
              and ((body.get("op") == "select" and set(body) == {"op","expected","files"}) or
                   (body.get("op") == "disconnect" and set(body) == {"op","expected"})), _INVALID)
        replacement = _decode(body["files"]) if body["op"] == "select" else None
    worker = None
    # Same order as _Watch._start. A new worker cannot acquire the old
    # source between discarding its cache and publishing a replacement.
    with source_watch._INIT:
        watch = getattr(service,"source_watch",None)
        with watch.lock if watch else nullcontext(), service.lock:
            _confirm(service, owner, source)
            if not hasattr(service,"_snapshot_owner"):
                service._snapshot_owner = owner
                service._snapshot_epoch = token_hex(32)
            result = _view(service, source)
            if body is not None:
                check(result["stamp"] == body["expected"], _STALE)
                check(replacement is not None or source is not None, _STALE)
                worker = _stop(watch)
                _confirm(service, owner, source)
                wb.legacy_source = replacement
                service._snapshot_epoch = token_hex(32)
                result = _view(service, replacement)
    if worker and worker.ident is not None:
        worker.join()
        _confirm(service, owner, replacement)
    return result


def close(service):
    """Called after Dialogue has stopped the monitor. CLI mounts belong to the launcher."""
    with source_watch._INIT:
        watch = getattr(service,"source_watch",None)
        with watch.lock if watch else nullcontext(), service.lock:
            wb = service.host.workbench
            if type(getattr(wb,"legacy_source",None)) is Selection:
                _stop(watch)
                wb.legacy_source = None

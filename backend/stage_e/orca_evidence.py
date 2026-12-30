"""Offline projection only. A pinned file digest is not a signature or a live grant."""
from base64 import b64decode, b64encode
from hashlib import sha256
import re
import secrets

from batch2_protocol import Refusal
from .channel_desk import _PRIVATE
from .dialogue_store import check, now
from .legacy_source import LegacyInvalid, _document, read_snapshot
from .room_transfers import _MAGIC, _PRIVATE as PRIVATE_FILE

NAME = "orca-evidence.json"
LIMIT = 16 * 1024 * 1024
# One original export, canonical base64 and a bounded JSON envelope.
REQUEST_LIMIT = 4 * ((LIMIT + 2) // 3) + 1024
FILE_LIMIT = 8 * 1024 * 1024
# seat_files.CHUNK, grouped to bound repeated reads of the pinned JSON.
CHUNK = 48 * 1024
BATCH = 16
_SALT = secrets.token_bytes(32)
_ERROR = "目标记录、独审版本或附件校验失败。请从隔离目录重新导出并核对摘要。"
_ACTIONS = {"muse.1":{"strategy"},"prince.1":{"communicate"},"zhongshu.1":{"plan","decompose"},
            "zhongshu.2":{"plan","decompose"},"shangshu.1":{"patrol"},"li_personnel.1":{"skills"},
            "hu.1":{"budget"},"li_ritual.1":{"document","communicate"},"bing.1":{"research"},
            "bing.2":{"research"},"xing.1":{"risk_report"},"gong.1":{"operations_report"},"gong.2":{"operations_report"}}
_STATES = {"ready","ready_finalize","ready_recover","paused","failed","cancelled","review_required",
           "review_rejected","reconciliation_required","approval_or_ancestor","accepted","waiting"}


def _require(ok):
    if not ok:
        raise ValueError


def _digest(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}",value)


def _count(value):
    return type(value) is int and 0 <= value < 2**53


def visible_reason(text):
    # Never shorten a private line into a seemingly safe excerpt.
    return (isinstance(text,str) and 0 < len(text) <= 600 and text.strip() == text and text.isprintable()
            and not _PRIVATE.search(text) and not PRIVATE_FILE.search(text)
            and not re.search(r"[/\\@~\x60]|[0-9]{7}|session|口令|会话标识",text,re.I))


def _returns(step):
    items = step["returns"]
    _require(isinstance(items,list) and 1 <= len(items) <= 4 and step["repairs"] <= 3)
    previous, rows = 0, []
    for item in items:
        _require(_count(item["claimRevision"]) and _count(item["revision"])
                 and previous < item["claimRevision"] < item["revision"] <= step["revision"]
                 and _digest(item["outputDigest"]) and _digest(item["evidenceDigest"])
                 and item["reviewer"] == "menxia.1" and item["reviewer"] != step["seat"]
                 and item["method"] in ("operator","model") and
                 (item["decision"] == "reject" or item["decision"] == "conditional" and item["method"] == "model"))
        row = {k:item[k] for k in ("claimRevision","revision","outputDigest","evidenceDigest",
                                   "reviewer","method","decision")}
        if "reason" in item:
            reason = item["reason"]
            _require(visible_reason(reason) and sha256(reason.encode()).hexdigest() == item["evidenceDigest"])
            row["reason"] = reason
        rows.append(row)
        previous = item["revision"]
    current = previous == step["revision"]
    _require(len(rows) == step["repairs"] + int(current)
             and (not current or step["state"] in ("paused","review_rejected"))
             and (step["state"] != "review_rejected" or current))
    return rows


def attachment(file, step, *, scanned=()):
    _require(step["state"] == "accepted" and _count(file["revision"]) and file["revision"] == step["revision"]
             and file["outputDigest"] == step["outputDigest"] and _digest(file["sha256"])
             and _count(file["size"]) and 0 < file["size"] <= FILE_LIMIT)
    kind = file["kind"]
    _require(isinstance(file["base64"],str) and len(file["base64"]) == 4*((file["size"]+2)//3))
    raw = b64decode(file["base64"],validate=True)
    _require(len(raw) == file["size"] and sha256(raw).hexdigest() == file["sha256"])
    if kind in ("md","markdown","txt"):
        if (kind,file["sha256"]) not in scanned:
            content = raw.decode("utf8")
            _require("\0" not in content and not _PRIVATE.search(content) and not PRIVATE_FILE.search(content))
    else:
        _require(kind in _MAGIC and raw.startswith(_MAGIC[kind]))
    return {key:file[key] for key in ("kind","sha256","size","step","revision","outputDigest")}


def project(data, at, selected=None, *, scanned=()):
    _require(data["schema"] == "orca-evidence/v1" and _count(data["at"]) and _count(data["expires"])
             and 0 < data["at"] <= at < data["expires"] and _count(data["planRevision"])
             and data["planRevision"] > 0 and _count(data["dispatchCount"])
             and data["phase"] in {"ready","waiting","blocked","waiting_user_acceptance","user_accepted","completed"}
             and isinstance(data["steps"],list) and 0 < len(data["steps"]) <= 256
             and isinstance(data["files"],list) and len(data["files"]) <= 16)
    result = {k:data[k] for k in ("at","expires","phase","planRevision","dispatchCount")}
    steps, files, deliveries = [], [], set()
    for i, step in enumerate(data["steps"]):
        _require(step["action"] in _ACTIONS.get(step["seat"],()) and step["state"] in _STATES and _count(step["revision"])
                 and _count(step["repairs"]) and isinstance(step["depends"],list) and len(step["depends"]) < len(data["steps"])
                 and len(set(step["depends"])) == len(step["depends"])
                 and all(_count(n) and n < len(data["steps"]) and n != i for n in step["depends"]))
        row = {k:step[k] for k in ("seat","action","state","revision","repairs","depends")}
        if "returns" in step:
            row["returns"] = _returns(step)
        review = step.get("review")
        if step["state"] == "accepted":
            _require(isinstance(review,dict) and _digest(step["outputDigest"]) and review["outputDigest"] == step["outputDigest"]
                     and _count(review["revision"]) and review["revision"] == step["revision"]
                     and review["reviewer"] == "menxia.1" and review["reviewer"] != step["seat"]
                     and review["method"] in ("operator","model") and review["decision"] == "approve"
                     and _digest(review["evidenceDigest"]))
            row.update(outputDigest=step["outputDigest"],review={k:review[k] for k in
                       ("method","reviewer","decision","revision","outputDigest","evidenceDigest")})
        else:
            _require(review is None and data["phase"] not in ("waiting_user_acceptance","user_accepted","completed"))
        if "delivery" in step:
            d = step["delivery"]
            _require(step["state"] == "accepted" and _digest(d["deliveryId"])
                     and d["deliveryId"] not in deliveries and len(deliveries) < 4
                     and _digest(d["patchSha256"]) and d["outputDigest"] == row["outputDigest"]
                     and _count(d["revision"]) and d["revision"] == row["revision"]
                     and _count(d["filesVerified"]) and 1 <= d["filesVerified"] <= 32
                     and re.fullmatch("[a-f0-9]{40}|[a-f0-9]{64}",d["baseCommit"])
                     and d["phase"] in ("absent","creating","candidate","changed","cleanup"))
            deliveries.add(d["deliveryId"])
            row["delivery"] = {k:d[k] for k in
                ("phase","revision","baseCommit","deliveryId","patchSha256","outputDigest","filesVerified")}
        steps.append(row)
    # Never show an accepted descendant of an unconfirmed or cyclic dependency.
    completed = set()
    for step in steps:
        if step["state"] == "accepted" or step.get("returns"):
            _require(all(steps[n]["state"] == "accepted" for n in step["depends"]))
    while len(completed) < len(steps):
        available = {i for i, step in enumerate(steps) if set(step["depends"]) <= completed}
        _require(len(available) > len(completed))
        completed = available
    for file in data["files"]:
        _require(_count(file["step"]) and file["step"] < len(steps))
        files.append(attachment(file,steps[file["step"]],scanned=scanned))
    if selected is not None:
        _require(_count(selected) and selected < len(files))
        return dict(file=selected,base64=data["files"][selected]["base64"],**files[selected])
    return dict(steps=steps,files=files,**result)


def _annotate(data, view):
    # Derived locally, never accepted from the copy or included in its signed
    # fields. An old review stays an old review, even on a conflicting file.
    from .dialogue_math import discrepancies
    for original, info in zip(data["files"], view["files"], strict=True):
        if info["kind"] in ("md","markdown","txt") and info["size"]<=65536:
            issues = discrepancies(b64decode(original["base64"],validate=True).decode("utf-8-sig"))
            if issues:
                info["arithmetic"] = issues


def _parts(file, offset, digest):
    size = file["size"]
    _require(_count(offset) and offset < size and offset % CHUNK == 0 and digest == file["sha256"])
    parts = []
    for start in range(offset,min(size,offset+BATCH*CHUNK),CHUNK):
        end = min(start+CHUNK,size)
        # CHUNK is divisible by three. Decode only the requested aligned range.
        raw = b64decode(file["base64"][start//3*4:((end+2)//3)*4],validate=True)
        _require(len(raw) == end-start)
        parts.append(dict(offset=start,next=end if end < size else None,
                          sha256=sha256(raw).hexdigest(),base64=b64encode(raw).decode()))
    return dict(parts=parts,**{k:v for k,v in file.items() if k != "base64"})


def _source(wb, book, root):
    info = root.lstat()
    # Detect remounts even if the exact same snapshot is present. No path in the API.
    key = repr((id(wb),id(book),wb.session,str(root),info.st_dev,info.st_ino)).encode()
    return sha256(_SALT+key).hexdigest()


def _inspect(service, body):
    """Check a browser-selected copy for this request only. Never mount the copy."""
    from .snapshot_selection import _owner
    host, wb, book, binding = _owner(service)
    session = wb.session
    check(getattr(wb,"orca_evidence_sha256",None) is None, "请先核对启动时指定的目标。")
    try:
        fields = {"op","name","size","snapshot","data"}
        has_file = set(body) == fields | {"file","source","sha256"}
        _require((has_file or set(body)==fields) and body["name"] == NAME)
        pin, size, encoded = body["snapshot"], body["size"], body["data"]
        _require(_digest(pin) and _count(size) and 0 < size <= LIMIT and
                 isinstance(encoded,str) and len(encoded) == 4*((size+2)//3))
        key = repr(("copy",id(service),id(wb),id(book),binding,session,pin)).encode()
        source = sha256(_SALT+key).hexdigest()
        if has_file:
            _require(body["source"] == source and _count(body["file"]) and _digest(body["sha256"]))
        raw = b64decode(encoded,validate=True)
        _require(len(raw)==size and sha256(raw).hexdigest()==pin and b64encode(raw).decode()==encoded)
        data = _document(raw)
        view = project(data,now())
        # Only accept the exporter's public fields. No extra names, paths or private notes.
        _require(data == dict(view,schema="orca-evidence/v1",files=data["files"]) and
                 all(item == dict(meta,base64=item["base64"]) for item,meta in zip(data["files"],view["files"])))
        if has_file:
            index = body["file"]
            _require(index < len(view["files"]) and view["files"][index]["sha256"] == body["sha256"])
            view = dict(file=index,**data["files"][index])
        else:
            _annotate(data,view)
        owner = _owner(service)
        _require(owner[0] is host and owner[1] is wb and owner[2] is book and owner[3] == binding and wb.session == session
                 and getattr(wb,"orca_evidence_sha256",None) is None and data["at"] <= now() < data["expires"])
        return dict(version=1,actionAllowed=False,connected=True,mode="copy",snapshot=pin,source=source,**view)
    except (KeyError,ValueError,TypeError,RecursionError,OverflowError,AttributeError):
        check(False,_ERROR)


def handle(service, body):
    host = service.host
    if getattr(host,"personal_space",False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    if isinstance(body,dict) and body.get("op") == "inspect":
        return _inspect(service,body)
    book = service.check()
    wb = host.workbench
    root = getattr(wb,"legacy_source",None)
    pin = getattr(wb,"orca_evidence_sha256",None)
    selected, partial = None, False
    if body is not None and body != {}:
        partial = isinstance(body,dict) and set(body)=={"snapshot","file","source","sha256","offset"}
        check(isinstance(body,dict) and (partial or set(body)=={"snapshot","file"}) and body["snapshot"]==pin
              and _count(body["file"]),_ERROR)
        selected = body["file"]
    result = dict(version=1,actionAllowed=False,connected=False)
    if root is None or pin is None:
        check(selected is None,_ERROR)
        return result
    try:
        _require(_digest(pin))
        source = _source(wb,book,root)
        if partial:
            _require(body["source"] == source and _digest(body["sha256"]) and _count(body["offset"])
                     and body["offset"] < FILE_LIMIT and body["offset"] % CHUNK == 0)
        data = read_snapshot(root,NAME,limit=LIMIT,sha256=pin)
        # Reuse only the text scan of identical bytes in this exact mount.
        # The pinned snapshot, reviews and every file hash are still rechecked.
        scope, scanned = getattr(service,"_orca_text_scan",(None,()))
        view = project(data,now(),selected,scanned=scanned if partial and scope == (source,pin) else ())
        if selected is None:
            _annotate(data,view)
        if partial:
            view = _parts(view,body["offset"],body["sha256"])
        result.update(view,snapshot=pin,source=source,connected=True)
        _require(service.check() is book and host.workbench is wb and root == wb.legacy_source
                 and pin == wb.orca_evidence_sha256 and _source(wb,book,root) == source
                 and getattr(host,"personal_space",False) is True and data["at"] <= now() < data["expires"])
        if selected is None:
            service._orca_text_scan = (source,pin),tuple((f["kind"],f["sha256"]) for f in view["files"]
                                                         if f["kind"] in ("md","markdown","txt"))
    except (LegacyInvalid,KeyError,ValueError,TypeError,RecursionError,OSError,AttributeError):
        check(False,_ERROR)
    return result

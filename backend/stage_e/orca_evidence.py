"""Offline projection only. A pinned file digest is not a signature or a live grant."""
from base64 import b64decode
from hashlib import sha256
import re

from batch2_protocol import Refusal
from .channel_desk import _PRIVATE
from .dialogue_store import check, now
from .legacy_source import LegacyInvalid, read_snapshot
from .room_transfers import _MAGIC, _PRIVATE as PRIVATE_FILE

NAME = "orca-evidence.json"
LIMIT = 16 * 1024 * 1024
FILE_LIMIT = 8 * 1024 * 1024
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


def attachment(file, step):
    _require(step["state"] == "accepted" and _count(file["revision"]) and file["revision"] == step["revision"]
             and file["outputDigest"] == step["outputDigest"] and _digest(file["sha256"])
             and _count(file["size"]) and 0 < file["size"] <= FILE_LIMIT)
    kind = file["kind"]
    _require(isinstance(file["base64"],str) and len(file["base64"]) == 4*((file["size"]+2)//3))
    raw = b64decode(file["base64"],validate=True)
    _require(len(raw) == file["size"] and sha256(raw).hexdigest() == file["sha256"])
    if kind in ("md","markdown","txt"):
        content = raw.decode("utf8")
        _require("\0" not in content and not _PRIVATE.search(content) and not PRIVATE_FILE.search(content))
    else:
        _require(kind in _MAGIC and raw.startswith(_MAGIC[kind]))
    return {key:file[key] for key in ("kind","sha256","size","step","revision","outputDigest")}


def project(data, at, selected=None):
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
        if step["state"] == "accepted":
            _require(all(steps[n]["state"] == "accepted" for n in step["depends"]))
    while len(completed) < len(steps):
        available = {i for i, step in enumerate(steps) if set(step["depends"]) <= completed}
        _require(len(available) > len(completed))
        completed = available
    for file in data["files"]:
        _require(_count(file["step"]) and file["step"] < len(steps))
        files.append(attachment(file,steps[file["step"]]))
    if selected is not None:
        _require(_count(selected) and selected < len(files))
        return dict(file=selected,base64=data["files"][selected]["base64"],**files[selected])
    return dict(steps=steps,files=files,**result)


def handle(service, body):
    host = service.host
    if getattr(host,"personal_space",False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    service.check()
    wb = host.workbench
    root = getattr(wb,"legacy_source",None)
    pin = getattr(wb,"orca_evidence_sha256",None)
    selected = None
    if body is not None and body != {}:
        check(isinstance(body,dict) and set(body)=={"snapshot","file"} and body["snapshot"]==pin
              and _count(body["file"]),_ERROR)
        selected = body["file"]
    result = dict(version=1,actionAllowed=False,connected=False)
    if root is None or pin is None:
        check(selected is None,_ERROR)
        return result
    try:
        _require(_digest(pin))
        data = read_snapshot(root,NAME,limit=LIMIT,sha256=pin)
        result.update(project(data,now(),selected),snapshot=pin,connected=True)
    except (LegacyInvalid,KeyError,ValueError,TypeError,RecursionError):
        check(False,_ERROR)
    service.check()
    check(host.workbench is wb and root == wb.legacy_source and pin == wb.orca_evidence_sha256
          and getattr(host,"personal_space",False) is True and now() < data["expires"],_ERROR)
    return result

"""Account for a local pre-start refusal without synthesizing a runtime receipt.

The dispatcher has already marked the send. Only this exact local response, not
silence, an exit code, or a missing file, permits settlement with zero steps.
"""
import json
import math
import os

from batch2_protocol import Refusal, digest

NO_STEP = [{"pool_id":"execution", "unit":"steps", "amount":0}]
CODE = "RESOURCE_REJECTED"
LABEL = "本机资源不足，已停止"
MESSAGE = "本机资源不足。被拒的步骤没有开工，未计执行步。此前的用量保留，本单不会自动重试。"
_KEYS = {"contract","invocationId","capabilityId","workspace","tier","status","finishedAtMs","reason","hostBefore"}


def _require(condition):
    if not condition:
        raise Refusal("UNCONFIRMED_ADMISSION")


def _unique(rows):
    _require(len(dict(rows)) == len(rows))
    return dict(rows)


def _check(host, key, cap, proof):
    inv = key["invocation_id"]
    folder = host.folder(key)
    ws, runtime = folder/"candidate", folder/"runtime"
    _require(set(proof)=={"key","exit","stdout"} and proof["key"]==key and proof["exit"]==5)
    text = proof["stdout"]
    _require(type(text) is str and 1 <= len(text) <= 16384)
    row = json.loads(text,object_pairs_hook=_unique)
    _require(type(row) is dict and set(row)==_KEYS and row["status"]=="resource_rejected"
             and cap in ("fn.fs.write", "fn.sha256", "fn.text.stats") and row["tier"]=="function"
             and row["contract"]=="gen-runtime/1" and row["invocationId"]==inv and row["capabilityId"]==cap
             and type(row["finishedAtMs"]) is int and row["finishedAtMs"] > 0
             and type(row["reason"]) is str and row["reason"].strip() and row["workspace"]==str(ws))
    before = row["hostBefore"]
    _require(type(before) is dict and all(type(before.get(k)) is int and before[k]>=0 for k in
             ("processCount","runtimeRssKb","memAvailableKb","memTotalKb"))
             and type(before.get("load1")) in (int,float) and math.isfinite(before["load1"]))
    # A confirmed rejection precedes every side effect and has no started flag.
    # A Rust pre-start refusal is never written to runtime/receipts.
    _require(ws.resolve(strict=True)==ws and not any(ws.iterdir()) and runtime.resolve(strict=True)==runtime)
    for root, name in (("receipts",inv+".json"), ("started",inv)):
        parent = runtime/root
        _require(parent.resolve(strict=True)==parent and parent.is_dir() and not os.path.lexists(parent/name))
    return row


def capture(host, key, cap, result):
    proof = dict(key=key, exit=result["_exit"], stdout=result["_refusal_stdout"])
    row = _check(host,key,cap,proof)
    _require(result==dict(row, _exit=5, _artifacts=[], _refusal_stdout=proof["stdout"]))
    ref = host.store("admission_refusal",proof)
    _require(ref==digest(["admission_refusal",proof]) and host.resolve(ref)==proof)
    return dict(invocation_id=key["invocation_id"], provider_id="local-"+digest(key),
                state="failed", refusal_ref=ref, usage=NO_STEP)


def verify(host, key, cap, ref):
    receipt = host.resolve(ref)
    _require(digest(["receipt",receipt])==ref and receipt["kind"]=="receipt"
             and receipt["key"]==key and receipt["usage"]==NO_STEP)
    raw = receipt["raw"]
    proof = host.resolve(raw["refusal_ref"])
    _require(raw==dict(invocation_id=key["invocation_id"], provider_id="local-"+digest(key),
                       state="failed", refusal_ref=digest(["admission_refusal",proof]), usage=NO_STEP)
             and raw["provider_id"]==receipt["provider_id"])
    _check(host,key,cap,proof)


def outcome(key, cap):
    return dict(invocationId=key["invocation_id"], capabilityId=cap, status="failed", reason=CODE)


def blocked(host, meta):
    """Only attribute a stop to capacity if the exact evidence still checks out."""
    from .org_bridge import restore_lease, unresolved
    data = meta.get("delegation",{})
    if meta.get("status")!="blocked" or not data or unresolved(data):
        return False
    try:
        refused = False
        for rec in data["history"]:
            raw = rec.get("receiver",{})
            if raw.get("reason")==CODE:
                lease = restore_lease(rec)
                ticket = lease.appointment.ticket
                if (rec.get("phase")!="failed" or rec.get("settled") is not True
                        or ticket.goal_id!=meta["goalId"] or ticket.unit_id!=rec["unit_id"]
                        or ticket.invocation_id!=rec["invocation_id"] or "refusalReceipt" not in raw
                        or not host.accounted(lease, raw)):
                    return False
                refused = True
            elif raw.get("status") not in ("succeeded","failed"):
                return False
        return refused
    except (OSError, ValueError, KeyError, TypeError, Refusal):
        return False

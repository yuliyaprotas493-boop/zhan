"""One durable claim per client intent in a single owner's workspace."""
from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
import re
import sqlite3
import uuid


@contextmanager
def command(wb, gid):
    """One mutator per goal, including cold handoffs from another server process."""
    path = wb.gdir(gid)
    if not path.is_dir():
        raise KeyError(gid)
    with (path / ".command.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Busy("目标仍在执行，请刷新现场，不要重复派发") from None
        yield


def submit(wb, body):
    key = body.get("requestId")
    if "requestId" not in body:
        gid = "g-" + uuid.uuid4().hex[:10]
        wb.gdir(gid).mkdir()
        with command(wb, gid):
            return _submit(wb, body, gid)
    if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", key):
        raise ValueError("无效的请求编号")
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False)
    digest = hashlib.sha256(raw.encode()).hexdigest()
    gid = "g-" + uuid.uuid4().hex[:10]
    # Commit before planning. Even a crash before meta.json must not allow a second send.
    with closing(sqlite3.connect(wb.root / ".requests.sqlite3", timeout=5)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS requests "
                   "(request TEXT PRIMARY KEY, digest TEXT NOT NULL, goal TEXT UNIQUE NOT NULL)")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT digest, goal FROM requests WHERE request=?", (key,)).fetchone()
        if row is None:
            db.execute("INSERT INTO requests VALUES (?,?,?)", (key, digest, gid))
    if row:
        if row[0] != digest:
            raise ValueError("请求编号已绑定其他内容，请明确修订目标")
        try:
            with command(wb, row[1]):
                return wb.view(row[1])
        except KeyError:
            raise ValueError("原请求已登记，现场尚未就绪，需核对后继续") from None
    wb.gdir(gid).mkdir()
    with command(wb, gid):
        return _submit(wb, body, gid)


def _submit(wb, body, gid):
    return wb.submit(str(body.get("text", "")), body.get("proposal"), body.get("dGoalId"),
                     execution_mode=body.get("executionMode"), seed_files=body.get("seedFiles"),
                     max_steps=body.get("maxSteps"), **({"_gid": gid} if gid else {}))


def facts(m, view):
    receipts = list(m["receipts"].values())
    units = view["kernel"]["units"]
    first = next((r for r in receipts if r.get("invocationId") and r.get("status") == "succeeded"), None)
    pending = {u["id"] for u in units if u["state"] in ("unknown", "running")}
    pending.update(r.get("unitId") or r.get("invocationId") for r in receipts if r.get("status") == "unknown")
    review = "独审待核"
    if view["task_passed"] and view["integrity_passed"]:
        review = "机器检查通过，独审待核"
    elif m["status"] in ("blocked", "rejected"):
        review = "执行未通过，不能交付"
    return {"owner": (first or {}).get("performedBy") or "执行者待核",
            "firstAction": ((first or {}).get("actionLabel") or "已有成功执行回执") if first else None,
            "firstInvocation": first.get("invocationId") if first else None,
            "receiptCount": len(receipts), "pending": len(pending),
            "handoffs": len(m["handoffs"]),
            "review": review, "acceptance": "尚无用户签收记录"}


def invoke_bound(wb, m, uid, invocation, run):
    """Once dispatch is possible, an uncertain result can never authorize another attempt."""
    from . import execution
    from .work_semantics import materialize_run
    goal = wb.gdir(m["goalId"])
    try:
        concrete = materialize_run(run, goal / "files")
        binding = getattr(wb, "member_binding", None) if "memberScope" in m else None
        if "memberScope" in m and binding is None:
            raise ValueError("member control unavailable")
        if binding is not None:
            lease = binding.before(wb, m, uid, invocation)
        receipt = execution.invoke(invocation, concrete,
                                   goal / "files", goal / "runtime")
        if (receipt.get("invocationId") != invocation or receipt.get("capabilityId") != run["capabilityId"]):
            raise ValueError("调用回执与当前执行不符，需核对")
        if binding is not None:
            binding.after(wb, m, uid, invocation, receipt, lease)
        return receipt
    except Exception:
        wb.apply_receipts(m, [{"unitId": uid, "outcome": "unknown"}])
        m["status"] = "needs_reconcile"
        wb.save(m)
        raise


class Busy(ValueError):
    """Another process still owns this goal."""

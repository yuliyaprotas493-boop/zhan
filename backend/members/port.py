"""Trusted in-process member port. Never serialize the private control handle to views."""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json

from .store import MemberStore, MemberError, LeaseConflict

VERSION = "zhan.batch2.v1"
SCOPE = ("org_id", "project_id", "goal_id", "revision")
IDS = ("unit_id", "attempt_id", "invocation_id")
OPS = {
    "acquire": ("member_id", "assignment_ref", "expected_epoch"),
    "check": ("member_id", "control_lease_id", "epoch"),
    "handoff": ("control_lease_id", "epoch", "next_member_id", "assignment_ref"),
    "release": ("control_lease_id", "epoch"),
    "history": (),
}


def string(v):
    return isinstance(v, str) and bool(v.strip())


def valid(m):
    if set(m) != {"v", "key", "op", "data"} or m["v"] != VERSION:
        return False
    k, op, d = m["key"], m["op"], m["data"]
    if not isinstance(k, dict) or set(k) != set(SCOPE + IDS):
        return False
    if not string(op) or op not in OPS or not isinstance(d, dict):
        return False
    if type(k["revision"]) is not int or k["revision"] < 1 or not all(string(k[x]) for x in SCOPE[:3]):
        return False
    depth = sum(k[x] is not None for x in IDS)
    if (not depth and op != "history") or not all(string(k[x]) for x in IDS[:depth]):
        return False
    for field in OPS[op]:
        val = d.get(field)
        if field.endswith("epoch"):
            if type(val) is not int or val < 0:
                return False
        elif not string(val):
            return False
    return True


def evidence(k, op, epoch):
    raw = json.dumps([k, op, epoch], sort_keys=True, separators=(",", ":")).encode()
    digest = sha256(raw).hexdigest()
    return [{"kind": "control", "ref": "control:" + digest, "sha256": digest}]


def granted(lease):
    return dict(member_id=lease["member_id"], epoch=lease["fence"],
                control_lease_id=lease["token"],
                expires_at=datetime.fromtimestamp(lease["expires_at"], timezone.utc).isoformat())


class MemberPort:
    def __init__(self, root, deps):
        self.root = Path((deps or {}).get("member_root") or root)
        self.deps = deps
        self._bound = None

    def registry_path(self, org_id):
        return self.root / "members" / sha256(org_id.encode()).hexdigest() / "registry.sqlite3"

    def bind_registry(self, org_id, registry):
        # Reuse the validated path, never a connection or cached permissions.
        if self._bound is not None or self.registry_path(org_id) != registry.path:
            raise MemberError("inconsistent member registry")
        self._bound = registry

    def registry(self, org_id):
        path = self.registry_path(org_id)
        if self._bound is None:
            return MemberStore(path)
        if self._bound.path != path:
            raise MemberError("unknown organization")
        return self._bound

    def proof(self, k, d):
        registry = self.registry(k["org_id"])
        with closing(registry._connect()) as db:
            row = db.execute("""SELECT l.* FROM leases l JOIN lease_versions v
                USING(project_id,goal_ref,unit_ref,fence)
                WHERE project_id=? AND goal_ref=? AND unit_ref=? AND fence=? AND v.revision=?
                AND v.revision=(SELECT MAX(revision) FROM lease_versions WHERE project_id=? AND goal_ref=?)""",
                (k["project_id"], k["goal_id"], k["unit_id"], d["epoch"], k["revision"],
                 k["project_id"], k["goal_id"])).fetchone()
        if not row or ("member_id" in d and d["member_id"] != row["member_id"]):
            raise LeaseConflict("stale control")
        lease = {x: row[x] for x in ("project_id","goal_ref","unit_ref","assignment_id","member_id",
                                    "runtime_id","model_id","fence")}
        lease["token"] = d["control_lease_id"]
        registry.assert_control(lease)
        return lease

    def history(self, registry, k):
        # Conservative coverage includes temporary and previous holders, even before a receipt.
        with closing(registry._connect()) as db:
            rows = db.execute("""SELECT h.*,v.revision,v.assignment_ref FROM lease_history h
                LEFT JOIN lease_versions v USING(project_id,goal_ref,unit_ref,fence)
                WHERE project_id=? AND goal_ref=? AND (v.revision IS NULL OR v.revision<=?)
                ORDER BY unit_ref,fence""", (k["project_id"], k["goal_id"], k["revision"])).fetchall()
        family = self.deps.get("model_family", lambda _: None)
        facts = registry.task_facts(k["project_id"], k["goal_id"])
        receipts = {(f["unit_ref"], f["fence"], f["assignment_id"]): f["source_ref"]
                    for f in facts if f["event_type"] == "receipt"}
        people = []
        for row in rows:
            name = family(row["model_id"])
            people.append(dict(member_id=row["member_id"], runtime_id=row["runtime_id"],
                               model_family=name if string(name) else None, evidence_ref=receipts.get(
                                   (row["unit_ref"], row["fence"], row["assignment_id"]), row["assignment_ref"])))
        record = {"scope": {x:k[x] for x in SCOPE}, "participants":people,
                  "coverage":"registered_leases", "legacy":any(r["revision"] is None for r in rows)}
        ref = self.deps["store"]("member_history", record)
        if not string(ref):
            raise MemberError("missing history reference")
        return dict(participants=people, history_ref=ref)

    def operate(self, op, k, d):
        registry = self.registry(k["org_id"])
        if op == "history":
            return self.history(registry, k)
        if op != "acquire":
            old = self.proof(k, d)
            if op == "check":
                return {"current": True}
            refs = evidence(k, op, old["fence"])
            if op == "release":
                registry.return_control(old, evidence=refs)
                return {"state":"released"}
        assignment = self.deps["resolve"](d["assignment_ref"])
        member = d["member_id" if op == "acquire" else "next_member_id"]
        if not isinstance(assignment, dict) or type(assignment.get("revision")) is not int or any(assignment.get(x) != k[x] for x in SCOPE + ("unit_id",)):
            raise MemberError("wrong assignment scope")
        aid = assignment["assignment_id"]
        if registry.get_assignment(aid)["member_id"] != member:
            raise MemberError("wrong assignment owner")
        args = dict(runtime_id=assignment["runtime_id"], model_id=assignment["model_id"],
                    binding=dict(revision=k["revision"], assignment_ref=d["assignment_ref"],
                                 expected_epoch=d.get("expected_epoch")))
        if op == "acquire":
            return granted(registry.acquire_control(aid, member_id=member, project_id=k["project_id"],
                           goal_ref=k["goal_id"], unit_ref=k["unit_id"], **args))
        return granted(registry.handoff_control(old, aid, evidence=refs, **args))

    def handle(self, message):
        m = message if isinstance(message, dict) else {}
        op, key = m.get("op"), m.get("key")
        def result(status, code, data=None):
            return dict(v=VERSION, op=op, key=key, status=status, code=code, data=data or {})
        if not valid(m):
            return result("denied", "INVALID_CONTRACT")
        try:
            return result("ok", "OK", self.operate(op, key, m["data"]))
        except LeaseConflict:
            if op == "check":
                return result("ok", "OK", {"current":False})
            return result("conflict", "STALE_VERSION")
        except (MemberError, KeyError, TypeError, OverflowError):
            return result("denied", "ASSIGNMENT_INVALID")
        except Exception:
            return result("error", "REGISTRY_UNAVAILABLE")


def build_port(*, root, deps):
    return MemberPort(root, deps)

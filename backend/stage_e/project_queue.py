"""Resume a bound local order using the existing request, goal and budget records."""
from contextlib import closing
import fcntl
import json
import os
import re
import sqlite3

from batch2_protocol import Refusal
from .org_bridge import restore_lease, unresolved
from .project_intent import DUPLICATES, HANDOVER, OBJECTIVE, preview
from .project_jobs import proposal
from .request_identity import REQUEST_TABLE, request_digest


def check_claims(host, ref, request=None):
    """Either one combined request or the original two, within the original cap."""
    options = host.approved_options
    claims = {}
    folder = host.root / "orders"
    if folder.is_symlink():
        raise Refusal("INVALID_ORDER_CLAIMS")
    for path in folder.iterdir() if folder.exists() else ():
        if not re.fullmatch("[a-f0-9]{64}", path.name):
            continue  # incomplete temporary publication
        if path.is_symlink() or not path.is_file() or path.name not in options.values():
            raise Refusal("INVALID_ORDER_CLAIMS")
        key = json.loads(path.read_bytes())
        if not isinstance(key, str) or not re.fullmatch("[a-zA-Z0-9._:-]{1,128}", key) or key in claims.values():
            raise Refusal("INVALID_ORDER_CLAIMS")
        claims[path.name] = key
    selected = set(claims) | ({ref} if ref else set())
    if options.get(HANDOVER) in selected and len(selected) > 1:
        raise Refusal("ORDER_ALREADY_CHOSEN")
    # A lost orders/ file cannot free an already registered budget share.
    root = host.workbench.root
    ledger = root / ".requests.sqlite3"
    rows = {}
    # Commit order is claim -> request -> goal directory. Read the latter
    # two in reverse so a concurrent new request never looks like a lost row.
    goals = {p.name for p in root.glob("g-*")}
    if ledger.is_symlink():
        raise Refusal("INVALID_ORDER_LEDGER")
    if ledger.exists():
        with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True)) as db:
            rows = {k: (d, g) for k, d, g in db.execute("SELECT request,digest,goal FROM requests")}
    elif claims or goals:
        raise Refusal("ORDER_CLAIM_LOST")
    elif request is not None:
        # Under the original exclusive orders lock. Publish the schema before
        # the first claim, so even a simultaneous replay can read a complete DB.
        with closing(sqlite3.connect(ledger)) as db, db:
            db.execute(REQUEST_TABLE)
    if not rows.keys() <= set(claims.values()) or not goals <= {g for d, g in rows.values()}:
        raise Refusal("ORDER_CLAIM_LOST")
    if request is not None and ref in claims and request != claims[ref]:
        raise Refusal("REQUEST_ALREADY_BOUND")
    return claims, rows


def remaining(host):
    options = host.approved_options
    folder = host.root / "orders"
    if not folder.exists():
        return list(options) if not any(host.workbench.root.glob("g-*")) else []
    fd = os.open(folder, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH)
        claims, _ = check_claims(host, None)
    finally:
        os.close(fd)
    if not claims:
        return list(options)
    if options.get(HANDOVER) in claims:
        return []
    return [name for name, ref in options.items() if name != HANDOVER and ref not in claims]


def validate_identity(host, ref, m, claims, rows):
    """One registration and one authorized proposal for replay or linking."""
    gid = m["goalId"]
    request = claims.get(ref)
    plan = host.plan(ref)
    body = dict(requestId=request, text=m["text"], proposal=proposal(ref, plan))
    if (not request or rows.get(request) != (request_digest(body), gid)
            or preview(host, m["text"])[1] != ref or m["kernelPlan"]["objective"] != m["text"]
            or m["proposal"] != proposal(ref, plan, gid) or m["generation"] != 1):
        raise Refusal("ORDER_IDENTITY_CHANGED")
    return body["proposal"]


class BackgroundOrder:
    def __init__(self, host, ref):
        self.host, self.ref = host, ref
        # One worker may serve many inputs. Keep the submit command short
        # when checking all inputs would require reusing at least one station.
        self.multiwave = frozenset(host.approved_options[k] for k in (OBJECTIVE, DUPLICATES)
            if k in host.approved_options and host.inventory_count > host.delegation.parallelism)

    def matches(self, m):
        ref = m["proposal"]["units"][0]["run"]["input"]["plan_ref"]
        return ref == self.ref or (ref in self.multiwave and hasattr(self.host, "auto_flow"))

    def accept(self, m):
        self.validate(m)
        wb, gid = self.host.workbench, m["goalId"]
        folder = wb.gdir(gid)
        for path in (folder / "meta.json", folder, wb.root):
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        wb.event(gid, "delegation_submitted")

    def validate(self, m):
        if not self.matches(m):
            raise Refusal("ORDER_IDENTITY_CHANGED")
        host, gid = self.host, m["goalId"]
        ref = m["proposal"]["units"][0]["run"]["input"]["plan_ref"]
        host._check_goal(gid)
        claims, rows = check_claims(host, ref)
        self.validate_work(m, validate_identity(host, ref, m, claims, rows))

    def validate_work(self, m, draft):
        host, gid = self.host, m["goalId"]
        data = m["delegation"]
        state = host.workbench.kstatus(m)
        done = {uid for uid, status in state.items() if status == "done"}
        if (unresolved(data) or set(state.values()) - {"done", "pending"}
                or set(state) != {u["id"] for u in draft["units"]}
                or m["attempts"] != dict.fromkeys(done, 1) or done != set(m["receipts"])
                or len(done) != len(data["history"]) or done != {r["unit_id"] for r in data["history"]}):
            raise Refusal("UNRESOLVED_BACKGROUND_WORK")
        pending = {}
        for rec in data["history"]:
            lease = restore_lease(rec)
            ticket = lease.appointment.ticket
            uid = rec["unit_id"]
            receipt = m["receipts"][uid]
            if (rec["phase"] not in ("awaiting_review", "reviewed") or rec.get("settled") is not True
                    or ticket.unit_id != uid or ticket.goal_id != gid or rec["invocation_id"] != ticket.invocation_id
                    or receipt["status"] != "succeeded" or receipt["invocationId"] != ticket.invocation_id
                    or rec["receiver"]["status"] != "succeeded" or not host.accounted(lease, rec["receiver"])):
                raise Refusal("UNRESOLVED_BACKGROUND_WORK")
            host.check_raw_receipt(host.key(ticket), rec["bundle"])
            if rec["phase"] == "awaiting_review":
                pending[uid] = ticket.invocation_id
            # Prior approval must still hold before any new dispatch. Once all
            # work is done, org_bridge.check_evidence rechecks every signature
            # together and returns changed participation histories to review.
            elif len(done) < len(state) and not host.review(
                    lease, rec["artifact_digest"], tuple(receipt["artifacts"]), bundle=rec["bundle"], evidence={}):
                raise Refusal("REVIEW_CHANGED")
        if data["pending"] != pending:
            raise Refusal("UNRESOLVED_BACKGROUND_WORK")

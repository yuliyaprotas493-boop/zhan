"""An owner's return is final for this delivery. Rework consumes a new bounded order."""
from contextlib import closing
from datetime import datetime, timezone
import os
import re
from uuid import uuid4

from batch2_protocol import Refusal, digest
from . import development_intake as intake
from .local_project import _publish
from .orchestrator import read_json
from .project_acceptance import _binding, _checked_delivery
from .request_identity import command
from .work_order import validate_feedback, require

KIND = "owner-return"


def _link(ref, record):
    return dict(goal=record["binding"]["goal"], capsule=record["binding"]["capsule"],
                reason=record["reason"], outputs=record["outputs"], receipt=ref)


def _decision(db, root, goal):
    """The database is authoritative. A projected receipt must never contradict it."""
    from .work_site import record
    row = db.execute("SELECT receipt,successor FROM development_returns WHERE goal=?", (goal,)).fetchone()
    marker = root/goal/"owner-return.json"
    if os.path.lexists(marker) and (not row or marker.is_symlink() or read_json(marker) != row[0]):
        raise Refusal("RETURN_REQUIRES_RECONCILIATION")
    if not row:
        return None
    ref, successor = row
    try:
        item = record(root.parent, KIND, ref)
    except FileNotFoundError:
        # A committed rework may have lost power before either content file
        # was published. Only its exact, still-pending pair is authoritative.
        if not successor:
            raise
        saved=db.execute("SELECT mandate FROM development_orders WHERE goal=?",(successor,)).fetchone()
        require(saved)
        child,item=intake.pending(db,saved[0])
        require(item is not None and digest([KIND,item])==ref and child["goal"]==successor
                and child["body"]["requestId"]=="return."+ref and child["afterReturn"]==_link(ref,item))
    require(item["binding"]["goal"] == goal and item["binding"]["rehearsal"] is False
            and item["successor"] == successor
            and (successor is None or re.fullmatch("g-[0-9a-f]{10}", successor))
            and db.execute("SELECT mandate FROM development_orders WHERE goal=?", (goal,)).fetchone()
            == (item["mandate"],) and not os.path.lexists(root/goal/"acceptance.json"))
    if successor:
        require(db.execute("SELECT 1 FROM development_orders WHERE goal=?", (successor,)).fetchone())
    return ref, item


def check_revision(db, root, mandate):
    """Both ProjectHost and the independent offline operators replay the parent edge."""
    previous = mandate["afterReturn"]
    require(type(previous) is dict and type(previous.get("goal")) is str
            and re.fullmatch("g-[0-9a-f]{10}",previous["goal"]))
    row = _decision(db,root,previous["goal"])
    require(row)
    ref, item = row
    body = mandate["body"]
    require(item["successor"] == mandate["goal"] and previous == _link(ref,item)
            and body["requestId"] == "return."+ref and item["intent"] == digest([body["project"], body["text"]])
            and read_json(root/previous["goal"]/"mandate.json") == item["mandate"])


def assert_not_returned(manager,gid):
    with closing(intake._db(manager,read_only=True)) as db:
        require(not _decision(db,manager.wb.root,gid), "本版已经退回，不能签收。")


def annotate(manager,rows):
    """Keep the owner's decision visible even when a different order is selected."""
    visible = {row["id"]:row for row in rows}
    with closing(intake._db(manager,read_only=True)) as db:
        for gid, in db.execute("SELECT goal FROM development_returns"):
            if gid not in visible:
                continue
            _, receipt = _decision(db,manager.wb.root,gid)
            visible[gid]["statusLabel"] = "本人已退回"
            next_row = visible.get(receipt["successor"])
            if next_row:
                subject=receipt["reason"][:80] if getattr(manager,"local_text",False) else next_row["title"]
                next_row["title"] = "修改 · "+subject


def project(manager, mandate, view, *, ready):
    gid = mandate["goal"]
    change = view["development"]
    if "afterReturn" in mandate:
        change["returnOf"] = {k:mandate["afterReturn"][k] for k in ("goal","reason")}
    if not ready:
        return
    state = view["projectDelivery"]
    with closing(intake._db(manager,read_only=True)) as db:
        row = _decision(db,manager.wb.root,gid)
        if not row:
            if (state["verified"] and not state["accepted"] and not state["rehearsal"]
                    and not os.path.lexists(manager.wb.gdir(gid)/"acceptance.json")):
                state["ownerReturn"] = dict(status="available",remaining=intake.remaining(manager,db))
            return
    _, decision = row
    require(decision["binding"] == _binding(manager.host,manager.wb.meta(gid)))
    result = state["ownerReturn"] = dict(status="returned",at=decision["at"],reason=decision["reason"])
    successor = decision["successor"]
    if successor:
        result["nextGoal"] = successor
    view["statusLabel"] = "本人已退回"
    view["executionFacts"]["acceptance"] = "本人退回，未签收"
    change["summary"] = ("本人已退回本版。修改工单已登记，须重新独审。" if successor else
                         "本人已退回本版，未安排新的施工。")
    if view.get("deliverable"):
        view["deliverable"]["review"] = "本人已退回本版，未签收。"


def _commit(manager,meta,mandate,reason,revise):
    gid = mandate["goal"]
    host = manager.host
    binding = _binding(host,meta)
    plan = host.plan(read_json(manager.wb.gdir(gid)/"approved-plan.json"))
    outputs = {j["output"]:j["expected_sha256"] for j in plan["jobs"]}
    original = mandate["body"]
    with closing(intake._db(manager)) as db, db:
        text_revision=revise and getattr(manager,"local_text",False)
        if text_revision:
            db.execute("PRAGMA cache_spill=OFF")
        db.execute("BEGIN IMMEDIATE")
        existing = _decision(db,manager.wb.root,gid)
        if existing:
            ref, item = existing
            require(item["binding"] == binding and item["reason"] == reason
                    and bool(item["successor"]) == revise and item["outputs"] == digest(outputs),
                    "本版已有另一项决定。")
            return ref,item["successor"]
        if revise and not intake.remaining(manager,db):
            raise Refusal("ENGINEERING_ORDER_LIMIT")
        if text_revision:
            from . import text_scope
            text_scope.parse_rule(reason)
            for other,_ in intake._matching(manager,db,dict(original,text=reason)):
                if other!=gid and not _decision(db,manager.wb.root,other) and intake._open(manager,other):
                    raise text_scope.NotApplicable("已有同样要求的工单。请查看原单，本版未退回。")
        successor = "g-"+uuid4().hex[:10] if revise else None
        item = dict(binding=binding,mandate=digest(["mandate",mandate]),outputs=digest(outputs),
                    intent=digest([original["project"],original["text"]]),reason=reason,successor=successor,
                    at=datetime.now(timezone.utc).isoformat())
        ref = digest([KIND,item]) if text_revision else host.store(KIND,item)
        if successor:
            body = manager.body(original["text"],"return."+ref)
            intake._register(manager,db,body,successor,after_return=_link(ref,item),
                             return_receipt=item if text_revision else None)
        db.execute("INSERT INTO development_returns VALUES (?,?,?)",(gid,ref,successor))
        if text_revision:
            # The return and its replacement order must stand or fall together.
            text_scope.checked_originals(manager)
        require(manager.current(mandate) and not os.path.lexists(manager.wb.gdir(gid)/"acceptance.json"))
        return ref,successor


def decide(manager,gid,body):
    require(manager.commissioned and not manager.host.rehearsal and body["action"] in ("close","revise"))
    validate_feedback(body["reason"])
    manager.host._check_goal(gid)
    folder = manager.wb.gdir(gid)
    with command(manager.wb,gid):
        require((folder/"meta.json").is_file() and not os.path.lexists(folder/"acceptance.json"))
        meta = _checked_delivery(manager.host,gid,body["capsuleSha256"])
        mandate = manager.mandate(gid)
        require(manager.current(mandate))
        ref,successor = _commit(manager,meta,mandate,body["reason"],body["action"]=="revise")
        # A lost response or crash here leaves one durable order. Only materialize the
        # committed mandate; never use a retry to enqueue the same work a second time.
        _publish(folder/"owner-return.json",ref)
    if successor and not os.path.lexists(manager.wb.gdir(successor)/"mandate.json"):
        with closing(intake._db(manager,read_only=True)) as db:
            saved, = db.execute("SELECT mandate FROM development_orders WHERE goal=?",(successor,)).fetchone()
        if intake._project(manager,successor,saved):
            manager.queue.enqueue(successor)
    manager.queue.publish(dict(goalId=gid))
    return manager.host.view(gid)

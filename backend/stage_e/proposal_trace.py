"""Reconcile a local author's authenticated inputs, controller, receipts and actual charges."""
from hashlib import sha256
import json
import os

from batch2_protocol import Refusal, digest
from .batch2_dispatch import call
from .offline_inference import CONTEXT, decode, request
from .orchestrator import read_json
from .ts_preflight import inspection_scope


def responsible(req):
    fields = req["schema"]["properties"]
    if "edits" in fields:
        return "engineering"
    if "locations" in fields:
        return "architecture"
    return "decision"


def key_for(manager, goal, unit):
    return dict(org_id=manager.host.scope["org_id"], project_id=manager.host.scope["project_id"],
                goal_id=goal, revision=1, unit_id=unit, attempt_id="1",
                invocation_id="i-" + digest([goal, unit, manager.host.roster_ref])[:32])


def check_call(manager, mandate, key, *, expected=None):
    """Only a completed terminal receipt with its own B settlement and C fact is reusable."""
    from .proposal_call import resources

    host = manager.host
    db = manager.registry
    gid = mandate["goal"]
    unit = key["unit_id"]
    folder = manager.wb.gdir(gid) / unit
    bound = read_json(folder / "bound.json")
    settled = read_json(folder / "settled.json")
    if (folder.is_symlink() or not bound or not settled or bound["key"] != key
            or key != key_for(manager, gid, unit)):
        raise Refusal("MISSING_PROPOSAL_RECORD")
    order = host.resolve(bound["order"])
    ctx = host.resolve(bound["context"])
    req = json.loads(ctx["text"])
    receipt = host.resolve(settled["receipt_ref"])
    token = key["invocation_id"]
    raw = host.raw(key)
    result = json.loads(raw)
    checksum = sha256(raw).hexdigest()
    counts = result["counts"]
    spend = resources(counts["total"])
    b = call(host.ports, key, "B", "lookup")
    if (b["state"] != "settled" or b["usage"] != spend or receipt["usage"] != spend
            or any(type(counts[k]) is not int or counts[k] < 0 for k in ("total", "prompt", "completion"))
            or not 0 < counts["total"] == counts["prompt"]+counts["completion"] <= CONTEXT
            or not counts["completion"] <= req["tokens"] or req["context"] != CONTEXT
            or result["engine"] != manager.config["engine"] or result["request"] != digest(req)
            or result["goalId"] != gid or result["invocationId"] != token
            or result["status"] not in ("succeeded","failed")
            or result["capabilityId"] != "local.code.proposal"
            or settled["state"] != result["status"] or receipt["key"] != key
            or receipt["provider_id"] != "offline-" + digest(result)
            or receipt["raw"] != dict(invocation_id=token, state=result["status"], provider_id=receipt["provider_id"],
                                      usage=spend, receipt_sha256=checksum)
            or digest(["receipt", receipt]) != settled["receipt_ref"]
            or receipt["request_hash"] != digest([order, bound["context"]])):
        raise Refusal("PROPOSAL_NOT_SETTLED")
    actor = mandate["team"][responsible(req)]["holder"]
    assignment = host.resolve(order["assignment_ref"])
    aid = assignment["assignment_id"]
    row = db.get_assignment(aid)
    facts = [f for f in db.task_facts(key["project_id"], gid, unit_ref=unit) if f["event_type"] == "receipt"]
    source = f'stage-e://{gid}/runtime/receipts/{token}'
    if (digest(["order", order]) != bound["order"] or order["key"] != key
            or order["resources"] != resources(CONTEXT) or order["member_id"] != actor
            or order["purpose"] != "change-proposal" or order["capability"] != "local.code.proposal"
            or order["clause_refs"] != [digest(mandate)]
            or order["inputs"] != ctx["source_refs"] or len(order["inputs"]) != 1
            or host.resolve(order["inputs"][0]) != dict(text=ctx["text"])
            or expected is not None and req != expected
            or any(assignment.get(k) != v for k, v in key.items())
            or assignment["runtime_id"] != token or assignment["model_id"] != manager.model
            or row["member_id"] != actor or row["authority_ref"] != digest(mandate)
            or row["project_id"] != key["project_id"] or row["goal_ref"] != gid or row["unit_ref"] != unit
            or len(facts) != 1 or facts[0]["late"] or facts[0]["assignment_id"] != aid
            or facts[0]["model_id"] != manager.model or facts[0]["runtime_id"] != token
            or facts[0]["member_id"] != actor or facts[0]["outcome"] != result["status"]
            or facts[0]["source_ref"] != source or facts[0]["source_system"] != "stage-e"
            or facts[0]["evidence"] != [dict(kind="task_receipt", ref=source, sha256=checksum)]):
        raise Refusal("UNBOUND_PROPOSAL_CALL")
    return result, dict(unit=unit, order=bound["order"], context=bound["context"], receipt=settled["receipt_ref"],
                        fact=facts[0]["fact_id"], sha256=checksum, tokens=counts["total"])


class _Unsent(Exception):
    pass


def previous_choice(manager, mandate, attempt, files, feedback):
    """Reuse a first decision only after replay and an authentic return for this goal."""
    if attempt != 2 or mandate.get("authorVersion",1)<12:
        return {}
    from .development_queue import _decision, serialized
    from .project_sources import read_source
    folder = manager.wb.gdir(mandate["goal"])
    ref = read_json(folder/"proposal-1.json")
    initial = manager.host.resolve(ref)
    if (digest(["proposal",initial])!=ref or initial["round"]!=1
            or initial["mandate"]!=digest(mandate)):
        raise Refusal("CHANGED_FIRST_PROPOSAL")
    replay(manager,mandate,1,files,"",initial)
    _, packet = manager.queue._build(mandate,initial)
    raw = serialized(packet)
    checksum = sha256(raw).hexdigest()
    verdict = read_json(folder/"decision-1.json")
    signed = _decision(manager.host,checksum,verdict)
    mailbox = manager.host.root/"trial-requests"
    if (read_json(folder/"trial-1.json")!=checksum or signed["decision"]!="revise"
            or signed["reason"]!=feedback or mailbox.is_symlink()
            or read_source(mailbox,dict(path=checksum+".json",sha256=checksum),len(raw))!=raw
            or (mailbox/(checksum+".decision")).is_symlink()
            or read_json(mailbox/(checksum+".decision"))!=verdict):
        raise Refusal("CHANGED_RETURN_REQUEST")
    return dict(previous=initial["result"]) if "selection" in initial["result"] else {}


def replay(manager, mandate, attempt, files, feedback, entry):
    """Reconstruct exactly what the proposal code saw. Never start inference during verification."""
    from .local_author import propose
    trace = []
    gid = mandate["goal"]

    def read(system, user, schema, limit):
        unit = f"proposal-{attempt}-{len(trace)+1}"
        key = key_for(manager, gid, unit)
        if (entry is None and not os.path.lexists(manager.wb.gdir(gid)/unit)
                and call(manager.host.ports,key,"B","lookup")["state"] == "absent"):
            raise _Unsent()
        result, evidence = check_call(manager, mandate, key, expected=request(
            system, user, schema, limit, engine=manager.config["engine"]))
        if result["status"] != "succeeded":
            raise Refusal("PROPOSAL_FAILED")
        trace.append(evidence)
        return decode(result["raw"])

    try:
        from .reuse_step import options
        rebuilt = propose(mandate["body"]["text"], files, read, feedback=feedback, version=mandate.get("authorVersion", 1),
                          **options(manager,mandate,attempt,live=False),
                          **previous_choice(manager,mandate,attempt,files,feedback))
    except _Unsent:
        if entry is not None or not 1 <= len(trace) < 4:
            raise Refusal("UNLINKED_PROPOSAL") from None
        return trace
    if entry is not None and entry["result"] != rebuilt or not trace or len(trace) > 4:
        raise Refusal("PROPOSAL_CHANGED")
    return trace


def revalidate(manager, mandate, attempt, feedback):
    """A decoder upgrade can unblock a fully accounted answer, never repeat an inference."""
    folder = manager.wb.gdir(mandate["goal"])
    prefix = f"proposal-{attempt}-"
    if (not (folder / f"requested-{attempt}.json").is_file()
            or os.path.lexists(folder / f"proposal-{attempt}.json")
            or os.path.lexists(folder / f"trial-{attempt}.json")
            or not manager.current(mandate)):
        raise Refusal("NOT_A_TECHNICAL_STOP")
    records = replay(manager, mandate, attempt, manager.queue._materials(), feedback, None)
    if {p.name for p in folder.glob(prefix+"*")} != {r["unit"] for r in records}:
        raise Refusal("UNRESOLVED_PROPOSAL_WORK")
    return dict(mandate=digest(mandate), attempt=attempt, calls=records)


@inspection_scope()
def audit(manager, mandate, plan):
    folder = manager.wb.gdir(mandate["goal"])
    if manager.queue.validate_approval(mandate) != plan or not manager.current(mandate):
        raise Refusal("DIFFERENT_TRIAL")
    files = manager.queue._materials()
    records = []
    from . import work_order
    if mandate.get("reviewProtocol")==work_order.TRIAL:
        # validate_approval above reconstructs every ticket, candidate, signed
        # revision and approved patch. No model invocation belongs to this mode.
        if (not manager.commissioned or manager.config["calls"]!=0
                or any(folder.glob("proposal-*-*")) or os.path.lexists(folder/"development-stop.json")):
            raise Refusal("UNRESOLVED_PROPOSAL_WORK")
        selected=manager.host.resolve(plan["proposal"])
        decision=read_json(folder/f'decision-{selected["round"]}.json')
        _, packet=manager.queue._build(mandate,selected)
        return dict(mandate=digest(mandate),trial=plan["trial"],decision=plan["decision"],
                    independentEvidence=decision["record"]["evidence"],calls=[],
                    submission=digest(packet["submission"]))
    feedback = ""
    for attempt in (1, 2):
        ref = read_json(folder / f"proposal-{attempt}.json")
        decision = read_json(folder / f"decision-{attempt}.json")
        records.extend(replay(manager, mandate, attempt, files, feedback, manager.host.resolve(ref)))
        if ref == plan["proposal"]:
            break
        feedback = decision["record"]["reason"]
    if ({p.name for p in folder.glob("proposal-*-*") if p.is_dir()} != {x["unit"] for x in records}
            or os.path.lexists(folder/"development-stop.json")):
        raise Refusal("UNRESOLVED_PROPOSAL_WORK")
    return dict(mandate=digest(mandate), trial=plan["trial"], decision=plan["decision"],
                independentEvidence=decision["record"]["evidence"], calls=records)

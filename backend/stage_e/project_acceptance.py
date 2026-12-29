"""Owner-session acceptance is separate from the sealed execution and reviewer records."""
from datetime import datetime, timezone
import os
import re
from .orchestrator import read_json, write_json
from .org_bridge import restore_lease
from .request_identity import command


def _save(path, record):
    write_json(path, record)
    with path.open("rb") as saved:
        os.fsync(saved.fileno())
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _passed(report, capsule):
    return bool(capsule and report.get("verifiedCapsule") == capsule
                and report.get("verdict") == "PASS" and report.get("task_passed") is True
                and report.get("integrity_passed") is True)


def _verified(host, directory, capsule):
    report = read_json(directory / "verification-report.json", {}) or {}
    trial = getattr(host.workbench, "trial", None)
    if trial is not None and (not trial.matches(report) or not trial.intact()):
        return False
    return _passed(report, capsule) and (report.get("ownerRequested") is True or
        (hasattr(host, "auto_flow") and report.get("automaticDeliveryCheck") is True))


def _binding(host, meta):
    return dict(goal=meta["goalId"], capsule=meta["capsule"]["integrity"],
                rehearsal=getattr(host, "rehearsal", False),
                artifacts={k: v["artifact_digest"] for k, v in meta["receipts"].items()})


def _order_progress(host, meta, view):
    """Read one inventory wave. A receipt, a review and a delivery are three different facts."""
    from .org_bridge import unresolved
    from .project_intent import OBJECTIVE, DUPLICATES, HANDOVER, COSTS
    kinds = {OBJECTIVE: "inventory", DUPLICATES: "duplicates", HANDOVER: "handover", COSTS: "costs"}
    orders = {ref: kinds[name] for name, ref in host.approved_options.items() if name in kinds}
    units = view["kernel"]["units"]
    refs = {u["run"]["input"].get("plan_ref") for u in meta["proposal"]["units"]}
    if len(refs) != 1 or not refs <= orders.keys() or len(units) < 2:
        return None
    ref, = refs
    items = {u["id"]: u for u in units}
    files = set(items) - {"index"}
    if (len(files) + 1 != len(units) or "index" not in items or
            items["index"]["capability"] != "fn.fs.write" or
            any(items[k]["capability"] != "fn.sha256" for k in files)):
        return None
    data = meta["delegation"]
    pending = data["pending"]
    receipts = meta["receipts"]
    if not pending.keys() <= items.keys() or any(
            not iid or receipts.get(k, {}).get("invocationId") != iid for k, iid in pending.items()):
        return None

    def succeeded(k):
        receipt = receipts.get(k, {})
        return (items[k]["state"] == "done" and receipt.get("status") == "succeeded"
                and receipt.get("unitId") == k and receipt.get("capabilityId") == items[k]["capability"])

    return dict(kind=orders[ref], inputCount=len(files), checked=sum(map(succeeded, files)),
                pendingInputs=len(files.intersection(pending)), pendingSummary="index" in pending,
                summaryReady=succeeded("index"), unsettled=bool(unresolved(data)))


def delivery_progress(view):
    """Project one goal's current evidence. Completion covers delivery only, never acceptance."""
    state = view["projectDelivery"]
    state.pop("progress", None)
    status = view["status"]
    if (status not in ("running", "awaiting_review", "completed") or view.get("paused")
            or (state.get("ownerReturn") or {}).get("status")=="returned"
            or any(state.get(k) for k in ("checkFailed", "attention", "releaseChanged"))
            or view.get("unknownUnits")):
        return
    work, change = state.get("work"), view.get("development")
    if bool(work)==bool(change):
        return
    if work:
        steps = ["接收目标", "校验原件", "生成汇总", "独审通过", "交付核验通过"]
        all_checked = work["inputCount"]>0 and work["checked"]==work["inputCount"]
        if (work["unsettled"] or not 0<=work["pendingInputs"]<=work["checked"]<=work["inputCount"]
                or (work["summaryReady"] and not all_checked)
                or (work["pendingSummary"] and not work["summaryReady"])):
            return
        done = 3 if work["summaryReady"] else 2 if all_checked else 1
        if status=="completed":
            if done!=3 or work["pendingSummary"] or work["pendingInputs"]:
                return
            done = 4
    else:
        steps = ["接收目标", "提出修改", "功能独审通过", "实际文件独审通过", "交付核验通过"]
        phase = change["phase"]
        if phase in ("queued", "preparing", "revision") and status=="running":
            done = 1
        elif phase=="trial" and status=="running" and change.get("paths"):
            done = 2
        elif change.get("review") and change.get("paths"):
            if phase in ("changing","review") and status!="completed":
                done = 3
            elif phase in ("verification","delivery") and status=="completed":
                done = 4
            else:
                return
        else:
            return
    if state.get("verified"):
        if done!=4 or not view.get("task_passed") or not view.get("integrity_passed"):
            return
        done = 5
    state["progress"] = dict(steps=steps, done=done)


def _recorded_approval(host, rec, key, receipt_hash):
    """Count D's recorded approval for this exact candidate. GET never reissues
    a request, imports a signature or replaces the full delivery recheck.
    """
    from batch2_protocol import digest
    trust = host.trusted_reviewer
    if trust is None or rec["phase"] != "reviewed":
        return False
    verdict, verification = rec["review"], rec["verification"]
    ref = verification["review_ref"]
    approval = host.resolve(ref)
    check = host.resolve(approval["check_ref"])
    bundle = dict(rec["bundle"], history_ref=verification["history_ref"])
    artifact, = rec["receiver"]["artifacts"]
    return (verdict["approved"] is True
            and verdict["invocation_id"] == key["invocation_id"]
            and verdict["artifact_digest"] == rec["artifact_digest"]
            and verdict["reviewer_id"] == trust["member"] != rec["member_id"]
            and trust["member"] != rec.get("group_lead")
            and digest(["review", approval]) == ref and approval["verdict"] == "pass"
            and approval["reviewer"] == {k: trust[k] for k in ("member", "instance", "family")}
            and re.fullmatch("[0-9a-f]{128}", approval["signature"])
            and all(approval[k] == bundle[k] for k in ("candidate_ref", "contract_ref", "history_ref"))
            and digest(["inventory-check", check]) == approval["check_ref"]
            and check["bundle"] == bundle and check["key"] == key and check["receipt_sha256"] == receipt_hash
            and check["output_sha256"] == artifact["sha256"])


def _attributed(host, meta, rec, expected, fact):
    """Join one Rust receipt to its task appointment and non-late member fact."""
    a = restore_lease(rec).appointment
    key = host.key(a.ticket)
    uid, iid = rec["unit_id"], rec["invocation_id"]
    receipt = meta["receipts"][uid]
    binding = host.resolve(a.appointment_id)
    candidate = host.resolve(rec["bundle"]["candidate_ref"])
    # split_verdicts already checked the raw runtime file against this proof.
    proof = host.resolve(candidate["receipt_ref"])
    receipt_hash = proof["raw"]["receipt_sha256"]
    same_fields = ("invocationId", "status", "capabilityId", "artifact_digest", "artifacts")
    if (rec["settled"] is not True or a.appointment_id != rec["appointment_id"]
            or a.member_id != expected or rec["member_id"] != expected or fact["member_id"] != expected
            or binding["assignment_id"] != fact["assignment_id"] or binding["runtime_id"] != iid
            or any(binding[k] != v or rec.get(k, v) != v for k, v in key.items())
            or fact["project_id"] != key["project_id"] or fact["goal_ref"] != key["goal_id"]
            or key["goal_id"] != meta["goalId"] or fact["unit_ref"] != uid
            or fact["outcome"] != "succeeded" or fact["model_id"] != "rust"
            or fact["evidence"] != [dict(kind="task_receipt", ref=fact["source_ref"], sha256=receipt_hash)]
            or proof["key"] != key or candidate["key"] != key
            or receipt["invocationId"] != iid or receipt["performedBy"] != expected
            or receipt["artifact_digest"] != rec["artifact_digest"] or receipt.get("exitCode") not in (0, None)
            or not receipt["artifacts"] or any(receipt[k] != rec["receiver"][k] for k in same_fields)):
        return False
    if uid in meta["delegation"]["pending"]:
        return rec["phase"] == "awaiting_review" and not rec.get("review") and not rec.get("verification")
    return _recorded_approval(host, rec, key, receipt_hash)


def _responsibility(host, meta, view, facts, people, ref, plan):
    from .project_jobs import proposal
    from .roster import LEAD, WORKERS
    state = view["projectDelivery"]
    work, data = state["work"], meta["delegation"]
    status = view["status"]
    if (status not in ("running", "awaiting_review", "completed") or view["paused"] or view["unknownUnits"]
            or any(state.get(k) for k in ("attention", "releaseChanged", "checkFailed"))
            or work["unsettled"] or data["coreScope"] != host.scope
            or status == "completed" and not view["task_passed"]
            or status == "awaiting_review" and not data["pending"]
            or any(row["status"] != "active" for row in people.values())):
        return None
    history = data["history"]
    if history and any(reason.startswith(("project_", "sealed_evidence_")) for reason in view["taskVerdict"]["reasons"]):
        return None
    workers = plan.get("worker_ids", WORKERS[:plan["lanes"]])
    if not workers or not set(workers) <= set(WORKERS):
        return None
    # Local orders bind the index to LEAD and rotate files through the approved
    # worker list. A station key, founder or standing seat conveys no such role.
    expected = {f"file-{i+1}": workers[i % len(workers)] for i in range(len(plan["inventory"]))}
    expected["index"] = LEAD
    units = {u["id"]: u["state"] for u in view["kernel"]["units"]}
    if (meta["proposal"] != proposal(ref, plan, meta["goalId"]) or units.keys() != expected.keys()
            or set(units.values()) - {"done", "pending"}
            or {uid for uid, step in units.items() if step == "done"} != meta["receipts"].keys()
            or len(history) != work["checked"] + int(work["summaryReady"])
            or len(history) != len(meta["receipts"]) or len(history) != len(facts)
            or {r["unit_id"] for r in history} != meta["receipts"].keys()
            or {r["invocation_id"] for r in history} != facts.keys()):
        return None
    trust = host.trusted_reviewer
    if trust is not None and (not re.fullmatch("[0-9a-f]{64}", trust["public_key"])
            or not all(isinstance(trust[k], str) and trust[k].strip() for k in ("member", "instance", "family"))):
        return None
    for rec in history:
        if not _attributed(host, meta, rec, expected[rec["unit_id"]], facts[rec["invocation_id"]]):
            return None
    if work["checked"] < work["inputCount"]:
        if work["summaryReady"] or status != "running":
            return None
        step = "check"
    elif work["pendingInputs"]:
        step = "reviewInputs"
    elif not work["summaryReady"]:
        step = "summarize"
    elif work["pendingSummary"]:
        step = "reviewSummary"
    elif status == "completed":
        step = "done" if state["accepted"] else "accept" if state["verified"] else "verify"
    else:
        return None
    return dict(checkers=[dict(id=p["id"], name=p["name"], checked=p["receipts"])
                          for p in state["participants"] if p["id"] != LEAD],
                summary=dict(id=LEAD, name=people[LEAD]["name"], done=work["summaryReady"]),
                review=dict(keyConfigured=trust is not None, approvedInputs=work["checked"] - work["pendingInputs"],
                            approvedSummary=work["summaryReady"] and not work["pendingSummary"]), next=step)


def project_state(wb, meta, view):
    _delivery_state(wb, meta, view)
    host = wb.project_host
    if not hasattr(host, "roster_ref"):
        return
    from batch2_protocol import Refusal
    from .member_activity import participant_snapshot
    state = view["projectDelivery"]
    work = _order_progress(host, meta, view) if hasattr(host, "approved_options") else None
    state["participants"], facts, people = participant_snapshot(host, meta, include_lead=bool(work))
    if work:
        state["work"] = work
        ref = meta["proposal"]["units"][0]["run"]["input"]["plan_ref"]
        plan = host.plan(ref)  # Reauthorize after reading the public member snapshot.
        try:
            chain = _responsibility(host, meta, view, facts, people, ref, plan)
        except (Refusal, KeyError, TypeError, ValueError, OSError):
            return  # Missing or inconsistent evidence cannot add a responsibility claim.
        if chain:
            work["responsibility"] = chain


def _delivery_state(wb, meta, view):
    host = wb.project_host
    notice = None
    if (view["status"]=="blocked"
            and any("refusalReceipt" in r for r in meta["receipts"].values())):
        from . import admission_refusal
        if admission_refusal.blocked(host,meta):
            notice = admission_refusal.MESSAGE
            view.update(statusLabel=admission_refusal.LABEL, verdictLabel=admission_refusal.MESSAGE,
                        taskVerdictLabel=admission_refusal.MESSAGE)
            if not view["runtime"]["receiptCount"] and view["cost"]["known"]:
                view["costLabel"] = "本机施工未开工，执行用量 0 步"
        else:
            notice = "未核对到完整的启动和结算记录。请先核实原单，暂时不要重新提交。"
            view.update(statusLabel="开工与结算依据需核对", costLabel="费用未知，不按零元计",
                        cost=dict(known=False,spentMicros=None,source="开工与结算依据需核对"))
    elif view["status"]=="needs_reconcile":
        notice = "有步骤还没有明确结果。本单不会自动重做，请先核对原来的执行记录。"
    directory = wb.gdir(meta["goalId"])
    capsule = view["capsuleIntegrity"]
    verified = (view["task_passed"] and view["integrity_passed"] and _verified(host, directory, capsule))
    rehearsal = getattr(host, "rehearsal", False)
    state = view["projectDelivery"] = dict(verified=verified, accepted=False, rehearsal=rehearsal)
    if notice:
        state["stopReason"] = notice
    if rehearsal and getattr(host, "trial_no_signer", False):
        state["trialNoSigner"] = True
    if hasattr(host, "auto_flow"):
        state.update(automatic=True, attention=meta["goalId"] in host.auto_flow.attention)
    if not verified:
        if hasattr(wb, "trial") and not wb.trial.intact():
            state.update(releaseChanged=True, attention=True)
        elif meta.get("status") == "completed":
            report = read_json(directory / "verification-report.json", {}) or {}
            if (capsule and report.get("verifiedCapsule") == capsule
                    and (report.get("verdict") in ("FAIL", "INCOMPLETE")
                         or report.get("verdict")=="PASS" and (report.get("automaticDeliveryCheck") is True
                                or report.get("ownerRequested") is True) and not _passed(report,capsule))):
                state.update(checkFailed=True, attention=True)
        return
    record = read_json(directory / "acceptance.json", {}) or {}
    if record.get("binding") != _binding(host, meta):
        return
    state.update(accepted=True, acceptedAt=record["at"], learned=len(record["experience"]),
                 pending=record["pending"])
    if getattr(host, "approved_objective", None) or hasattr(host,"changes"):
        db = host.ports["C"].target.registry(host.scope["org_id"])
        methods = []
        for rec in meta["delegation"]["history"]:
            iid = rec["invocation_id"]
            if iid not in record["experience"]:
                continue
            row = db.get_experience(record["experience"][iid])
            if (row["member_id"] != rec["member_id"] or row["project_id"] != host.scope["project_id"]
                    or row["status"] not in ("candidate", "confirmed")
                    or not any(item["ref"] == f'stage-e://{meta["goalId"]}/runtime/receipts/{iid}'
                               for item in row["evidence"])):
                continue
            methods.append(row["method"])
        if hasattr(host,"changes"):
            from .development_learning import methods as author_methods
            techniques = author_methods(host, meta, record, delivery=state)
            state["handoffLearned" if getattr(host.changes,"commissioned",False) else "authorLearned"] = len(techniques)
            methods = techniques + methods
        state.update(learned=len(methods), methods=list(dict.fromkeys(methods)))
    label = "演练签收已记录" if rehearsal else "已签收本版交付"
    view["executionFacts"]["acceptance"] = label
    view["deliverable"]["review"] = "独审已通过，" + label


def _checked_delivery(host, gid, capsule):
    """Shared by both exclusive owner decisions, under the same per-goal lock."""
    wb = host.workbench
    host._check_goal(gid)
    meta = wb.meta(gid)
    if (meta["status"] != "completed" or not isinstance(capsule, str)
            or capsule != (meta.get("capsule") or {}).get("integrity")
            or not _verified(host, wb.gdir(gid), capsule)):
        raise ValueError("verify current delivery first")
    from .project_verification import owner_verify
    if not _passed(owner_verify(wb, gid), capsule):
        raise ValueError("delivery changed")
    host._check_goal(gid)
    if wb.meta(gid) != meta:
        raise ValueError("version changed")
    return meta


def accept(host, gid, capsule):
    wb = host.workbench
    with command(wb, gid):
        directory = wb.gdir(gid)
        meta = _checked_delivery(host, gid, capsule)
        if getattr(getattr(host,"changes",None),"commissioned",False):
            from .owner_return import assert_not_returned
            assert_not_returned(host.changes,gid)
        binding = _binding(host, meta)
        path = directory / "acceptance.json"
        record = read_json(path, {}) or {}
        retain = getattr(host, "accept_retain", None)
        if record.get("binding") != binding:
            if record:
                from batch2_protocol import digest
                _save(directory / ("acceptance-" + digest(record) + ".json"), record)
            record = dict(binding=binding, at=datetime.now(timezone.utc).isoformat(),
                          experience={}, pending=callable(retain))
            _save(path, record)
        # Durable receipt precedes learning. Retrying cannot duplicate a member fact.
        if record["pending"] and callable(retain):
            for rec in meta["delegation"]["history"]:
                iid = rec["invocation_id"]
                if rec["phase"] != "reviewed" or iid in record["experience"]:
                    continue
                host._check_goal(gid)
                exp = host.learn(restore_lease(rec), rec, retain=retain)
                if exp in ("not_authorized", "temporary"):
                    continue
                record["experience"][iid] = exp
                _save(path, record)
            if hasattr(host,"changes"):
                from .development_learning import retain as keep_authorship
                keep_authorship(host, meta, record, lambda: _save(path,record))
            record["pending"] = False
            _save(path, record)
        return host.view(gid)

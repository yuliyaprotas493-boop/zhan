"""E owns transitions. G receives immutable tickets, never the goal or a shared budget.

The durable boundary is Workbench.meta + genkernel running. The existing request
claim and command lock cover HTTP retries. A lost response is never a retry grant.
"""
from __future__ import annotations

import copy
import fcntl
import os
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import nullcontext
from functools import partial
from dataclasses import asdict

from stage_g.dispatch import (Appointment, Lease, Ports, Ticket, Verdict, dispatch,
                              manifest, run_digest, valid_until, validate_run)
from . import authority
from .orchestrator import activate, complete_finished_stations
from .planner import AUTHORITY
from .station_plan import station_key_for_unit


def projection(data):
    fields = ("goal_id", "revision", "unit_id", "attempt_id", "invocation_id", "station", "member_id",
              "lease_id", "artifact_digest", "group", "group_lead", "phase", "settled", "review")
    return {"mode": data["mode"], "groups": data["groups"],
            "attempts": [{k: r[k] for k in fields if k in r} for r in data["history"]]}


def phase(wb, m, rec, state):
    rec["phase"] = state
    wb.event(m["goalId"], "delegated_" + state, unitId=rec["unit_id"],
             invocationId=rec["invocation_id"])


def station(org, ticket):
    check = getattr(org, "check_station", None)
    if check is not None:
        return check(ticket.goal_id, ticket.station, ticket.revision,
                     ticket.station_generation, ticket.outputs) is True
    snap = org.snapshot(ticket.goal_id)
    if snap["goals"][ticket.goal_id]["intentGeneration"] != ticket.revision:
        return False
    s = next((s for s in snap["stations"] if s["id"] == ticket.station), None)
    return (s and s["state"] == "active" and not s["staleIntent"] and s["resource"]
            and s["generation"] == ticket.station_generation
            and all(org.check_write(ticket.station, p).get("ok") is True for p in ticket.outputs))


def authorized(wb, m, org, lease):
    a = lease.appointment
    ticket = a.ticket
    if not station(org, ticket) or wb.delegation.authorized(lease) is not True:
        return False
    if m.get("authority"):
        # Use a private snapshot in worker threads. A changed contract needs replanning.
        g = authority.gate(wb, copy.deepcopy(m), "delegate:" + ticket.unit_id)
        if not g["allowed"] or g["snapshot"]["planRevision"] != m["authority"]["boundPlanRevision"]:
            return False
    return valid_until(lease.expires_at) and valid_until(a.expires_at)


def input_scope(wb, m, uid, material):
    """Only reviewed ancestors, approved decisions and this unit's spilled inputs."""
    deps = {u["id"]: u["dependsOn"] for u in m["kernelPlan"]["execution"]["units"]}
    stack, seen = list(deps[uid]), set()
    while stack:
        dep = stack.pop()
        if dep in seen:
            continue
        seen.add(dep)
        stack.extend(deps[dep])
        if dep in m["delegation"]["pending"]:
            raise ValueError("dependency awaiting review")
        decision = m["decisions"].get("d-" + dep)
        if decision and decision.get("artifact"):
            arts, _ = manifest(wb.gdir(m["goalId"]) / "files", [decision["artifact"]])
        else:
            arts = m["receipts"][dep]["artifacts"]
        for artifact in arts:
            material[artifact["path"]] = artifact["sha256"]
    return tuple(sorted(material.items()))


def prepare(wb, m, org, uid, busy, leases):
    ports = wb.delegation
    unit = wb.unit(m, uid)
    key = station_key_for_unit(m["proposal"], unit)
    data = m["delegation"]
    sid = data["stations"].get(key)
    if ("station", sid) in busy:
        return None
    st = next((s for s in org.snapshot(m["goalId"])["stations"] if s["id"] == sid and s["key"] == key), None)
    if not st or st["state"] not in ("active", "proposed", "waiting"):
        raise ValueError("no admitted station")
    outputs, material = validate_run(m["goalId"], unit)
    inputs = input_scope(wb, m, uid, material)
    for rel in outputs:
        dest = wb.gdir(m["goalId"]) / "files" / rel
        if dest.resolve() != dest or dest.exists():
            raise ValueError("output already occupied")
    attempt = m["attempts"].get(uid, 0) + 1
    if attempt > 1:
        prior = m["receipts"].get(uid, {})
        if not (attempt == 2 and ports.rework == 1 and prior.get("retryable") is True
                and prior.get("status") == "failed" and wb.kstatus(m)[uid] == "failed"):
            raise ValueError("replay forbidden")
    inv = "i-" + uuid.uuid4().hex
    t = Ticket(m["goalId"], m["generation"], uid, f"{m['goalId']}.{uid}.a{attempt}", inv, sid,
               st["generation"], unit["capability"], outputs, m["kernelPlan"]["structureDigest"],
               run_digest(unit["run"]), inputs, data["groups"].get(uid))
    rec = asdict(t)
    data["history"].append(rec)
    phase(wb, m, rec, "planned")
    if ports.cancelled(t) is not False:
        phase(wb, m, rec, "cancelled")
        raise ValueError("cancelled")
    bound = "coreScope" in data
    if bound:
        # The host may persist an assignment before returning. Preserve the
        # invocation for reconciliation even if this process dies in appoint.
        rec["appointmentPending"] = True
        wb.save(m)
    a = ports.appoint(t)
    if bound:
        rec["appointmentPending"] = False
    if (not isinstance(a, Appointment) or a.ticket != t or not valid_until(a.expires_at)
            or not all(isinstance(x, str) and x.strip() for x in (a.member_id, a.appointment_id))):
        raise ValueError("no valid appointment")
    if bound and ("member", a.member_id) not in busy:
        # This handle only binds identity. B is reserved later inside A.
        lease = ports.core.bind(a)
        leases.append((lease, rec))
        rec.update(lease_id=lease.lease_id, lease=asdict(lease))
    if t.group:
        leads = data.setdefault("groupLeads", {})
        if (not isinstance(a.group_lead, str) or not a.group_lead.strip()
                or leads.setdefault(t.group, a.group_lead) != a.group_lead):
            raise ValueError("missing or conflicting group lead")
        rec["group_lead"] = a.group_lead
    if ("member", a.member_id) in busy:
        phase(wb, m, rec, "deferred")
        return None
    rec.update(member_id=a.member_id, appointment_id=a.appointment_id)
    phase(wb, m, rec, "assigned")
    if not activate(org, sid) or not station(org, t):
        raise ValueError("station not active or outside ownership")
    phase(wb, m, rec, "admitted")
    if not bound:
        rec["reservationPending"] = True
        wb.save(m)  # orphaned reservation keys require reconciliation, never a second reserve
        lease = ports.reserve(a)
        if lease is None:
            rec["reservationPending"] = False
            raise ValueError("budget refused")
        if not isinstance(lease, Lease) or lease.appointment != a or not isinstance(lease.lease_id, str) or not lease.lease_id.strip():
            raise ValueError("budget or lease refused")
        leases.append((lease, rec))
        rec.update(lease_id=lease.lease_id, lease=asdict(lease), reservationPending=False)
    if ("lease", lease.lease_id) in busy or not authorized(wb, m, org, lease):
        raise ValueError("lease conflict or revoked")
    busy.update({("station", sid), ("member", a.member_id), ("lease", lease.lease_id)})
    wb.save(m)
    return lease


def review(wb, m, rec, lease):
    """A pending review may be looked up again, never rerun the worker."""
    uid = rec["unit_id"]
    files = wb.gdir(m["goalId"]) / "files"
    artifacts, digest = manifest(files, rec["outputs"])
    if digest != rec["artifact_digest"]:
        raise ValueError("changed candidate")
    kwargs = {"bundle": rec["bundle"], "evidence": rec.setdefault("verification", {})} if "coreScope" in m["delegation"] else {}
    verdict = wb.delegation.review(lease, digest, tuple(artifacts), **kwargs)
    if verdict is None:
        return
    if (not isinstance(verdict, Verdict) or verdict.approved is not True
            or verdict.invocation_id != rec["invocation_id"] or verdict.artifact_digest != digest
            or not isinstance(verdict.reviewer_id, str) or not verdict.reviewer_id.strip()
            or verdict.reviewer_id == rec["member_id"] or manifest(files, rec["outputs"])[1] != digest):
        raise ValueError("review not valid for this artifact")
    rec["review"] = asdict(verdict)
    del m["delegation"]["pending"][uid]
    phase(wb, m, rec, "reviewed")


def restore_lease(rec):
    a = rec["lease"]["appointment"]
    t = a["ticket"]
    ticket = Ticket(**dict(t, outputs=tuple(t["outputs"]), inputs=tuple(map(tuple, t["inputs"]))))
    return Lease(Appointment(**dict(a, ticket=ticket)), rec["lease_id"], rec["lease"]["expires_at"])


def finish(wb, m, org, lease, rec, result):
    if "coreScope" in m["delegation"]:
        summary, output, evidence = result
        if "interval" in evidence:
            rec["runtimeIntervalNs"] = evidence["interval"]
        if "bundle" in evidence:
            rec["bundle"] = evidence["bundle"]
    else:
        summary, output = result
    uid = rec["unit_id"]
    t = lease.appointment.ticket
    status = summary["status"]
    if summary.get("invocationId") == t.invocation_id and (
            status == "succeeded" or summary.get("startConfirmed") is True):
        phase(wb, m, rec, "started")  # evidenced by the receiver, not by activation
    rec["receiver"] = copy.deepcopy(summary)
    wb.save(m)
    if status == "succeeded":
        if wb.delegation.cancelled(t) is not False or not authorized(wb, m, org, lease):
            status = "cancelled"
        else:
            files = wb.gdir(t.goal_id) / "files"
            for rel, content in output.items():
                dest = files / rel
                if dest.resolve() != dest or dest.exists():
                    raise ValueError("indirect destination")
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name("." + t.invocation_id)
                with tmp.open("xb") as f:
                    f.write(content)
                try:
                    os.link(tmp, dest)  # atomic, never overwrite a concurrent change
                finally:
                    tmp.unlink()
            if manifest(files, t.outputs)[1] != summary["artifact_digest"]:
                raise ValueError("publication mismatch")
    if status != "succeeded":
        summary = dict(summary, status=status, artifacts=[])
    summary.update(unitId=uid, station=t.station, attempt=m["attempts"][uid],
                   performedBy=rec["member_id"], actionLabel=wb.unit(m, uid)["purpose"],
                   attempt_id=t.attempt_id, lease_id=lease.lease_id)
    m["receipts"][uid] = summary
    outcome = {"succeeded": "done", "cancelled": "cancelled", "denied": "cancelled",
               "unknown": "unknown", "failed": "failed"}[status]
    wb.apply_receipts(m, [{"unitId": uid, "outcome": outcome,
                           "artifactRefs": [a["path"] for a in summary["artifacts"]]}])
    if outcome == "done":
        rec["artifact_digest"] = summary["artifact_digest"]
        phase(wb, m, rec, "executed")
        for artifact in summary["artifacts"]:
            rel = artifact["path"]
            posted = org.post(t.station, "artifact", f"{uid} {rel}", path=rel)
            if posted.get("ok") is not True or posted.get("sha256") != artifact["sha256"]:
                raise ValueError("board evidence mismatch")
        m["delegation"]["pending"][uid] = t.invocation_id
        phase(wb, m, rec, "awaiting_review")
    else:
        phase(wb, m, rec, outcome)
        if outcome == "unknown":
            org.fail(t.station, "unknown invocation", result_known=False)
    wb.save(m)


def wave(wb, m, org, ready):
    ports = wb.delegation
    busy, leases = set(), []
    ceiling = (m["kernelPlan"]["execution"]["maxParallel"] if "coreScope" in m["delegation"]
               else AUTHORITY["maxParallel"])
    try:
        for uid in ready:
            if len(leases) >= min(ports.parallelism, ceiling):
                break
            if wb.unit(m, uid)["run"].get("kind") != "decision":
                prepare(wb, m, org, uid, busy, leases)
        if not leases:
            raise ValueError("no eligible work")
        # Conservative crash fence, distinct from actual start evidence.
        starts = []
        for lease, rec in leases:
            uid = rec["unit_id"]
            m["attempts"][uid] = m["attempts"].get(uid, 0) + 1
            starts.append({"unitId": uid, "outcome": "started"})
            phase(wb, m, rec, "dispatching")
        wb.apply_receipts(m, starts)
        wb.save(m)
        core = ports.core if "coreScope" in m["delegation"] else None
        worker = core.worker if core else partial(dispatch, ports)
        with (nullcontext(core.pool) if core else ThreadPoolExecutor(max_workers=len(leases))) as pool:
            jobs = []
            try:
                for lease, rec in leases:
                    run = copy.deepcopy(wb.unit(m, rec["unit_id"])["run"])
                    jobs.append(pool.submit(worker, lease, run, wb.gdir(m["goalId"]),
                                            lambda l: authorized(wb, m, org, l),
                                            **({"attempt": m["attempts"][rec["unit_id"]]} if core else {})))
            finally:
                # Shared workers must finish even if another submission failed.
                wait(jobs)
            results = [job.result() for job in jobs]
        for (lease, rec), result in zip(leases, results):
            finish(wb, m, org, lease, rec, result)
        if core and any("refusalReceipt" in rec.get("receiver",{}) for _,rec in leases):
            # No new attempt or station may be allocated for this wave.
            # The finally block still accounts for every sibling.
            raise ValueError("RESOURCE_REJECTED")
        complete_finished_stations(wb, m, org)
    finally:
        for lease, rec in leases:
            fallback = "unknown" if rec["phase"] == "dispatching" else "not_sent"
            try:
                rec["settled"] = ports.settle(lease, copy.deepcopy(rec.get("receiver", {"status": fallback}))) is True
            except Exception:
                rec["settled"] = False
            if not rec["settled"]:
                m["delegation"]["settlementPending"] = True
            elif "coreScope" in m["delegation"] and ports.core.release_temp is not None:
                try:
                    rec["workerRelease"] = ports.core.release_worker(lease)
                except Exception:
                    rec["workerRelease"] = "unconfirmed"
        wb.save(m)


def unresolved(data):
    return data.get("settlementPending") or any(
        r.get("appointmentPending") or r.get("reservationPending") or ("lease" in r and not r.get("settled")) for r in data["history"])


def check_evidence(wb, m, status, final):
    """Manual reconciliation or a changed file cannot silently stand in for review."""
    data = m["delegation"]
    by_unit = {r["unit_id"]: r for r in data["history"]}
    for uid, state in status.items():
        if state != "done" or wb.unit(m, uid)["run"].get("kind") == "decision":
            continue
        rec = by_unit.get(uid, {})
        if rec.get("phase") != "reviewed":
            raise ValueError("review evidence missing")
        if final:
            artifacts, digest = manifest(wb.gdir(m["goalId"]) / "files", rec["outputs"])
            if digest != rec["artifact_digest"]:
                raise ValueError("reviewed output changed")
            if "coreScope" in data:
                verdict = wb.delegation.review(restore_lease(rec), digest, tuple(artifacts),
                                               bundle=rec["bundle"], evidence=rec["verification"])
                if verdict is None:
                    # A later participant changed C.history. Only a new signature can
                    # restore approval. Never rerun already published work.
                    data["pending"][uid] = rec["invocation_id"]
                    rec.pop("review", None)
                    rec.pop("verification", None)
                    phase(wb, m, rec, "awaiting_review")
                elif asdict(verdict) != rec["review"]:
                    raise ValueError("final review no longer current")


def advance(wb, m, org):
    from .control import open_or_settle_decision
    from .handoff import seal

    gid = m["goalId"]
    data = m["delegation"]
    try:
        if not isinstance(wb.delegation, Ports) or not all(callable(getattr(wb.delegation, name))
                for name in ("appoint", "reserve", "authorized", "settle", "receive", "review", "cancelled")):
            raise ValueError("delegation adapters required")
        if data.get("coreScope") != getattr(wb.delegation, "core_scope", None):
            raise ValueError("changed delegation authority")
        if data["plan"] != m["kernelPlan"]["structureDigest"] or not data.get("stations"):
            raise ValueError("plan requires new admission")
        for _ in range(len(m["proposal"]["units"]) * 2 + 1):
            status = wb.kstatus(m)
            if unresolved(data) or any(s in ("running", "unknown") for s in status.values()):
                m["status"] = "needs_reconcile"
                break
            if data.get("authorityGoal") and (m.get("authority") or {}).get("dGoalId") != data["authorityGoal"]:
                raise ValueError("unbound authority")
            if m.get("authority"):
                gate = authority.gate(wb, m, "advance")
                if not gate["allowed"] or gate["snapshot"]["planRevision"] != m["authority"]["boundPlanRevision"]:
                    m["status"] = "paused_by_authority"
                    break
            if m["paused"]:
                m["status"] = "paused"
                break
            if any(d["state"] == "pending" for d in m["decisions"].values()):
                m["status"] = "awaiting_decision"
                break
            deps = {u["id"]: u["dependsOn"] for u in m["kernelPlan"]["execution"]["units"]}
            # A project batch has a single fan-in. Avoid querying every signature
            # after each partial wave, before all sibling identities are known.
            gathering = (getattr(getattr(wb.delegation, "core", None), "batch_review", False)
                         and any(not deps[k] and v in ("pending", "failed") for k, v in status.items()))
            for rec in data["history"]:
                if not gathering and rec["invocation_id"] == data["pending"].get(rec["unit_id"]):
                    review(wb, m, rec, restore_lease(rec))
            final = not data["pending"] and all(s == "done" for s in status.values())
            check_evidence(wb, m, {k: v for k, v in status.items() if k not in data["pending"]}, final)
            if final and data["pending"]:
                m["status"] = "awaiting_review"
                break
            if any(s == "cancelled" for s in status.values()):
                raise ValueError("cancelled unit")
            if final:
                complete_finished_stations(wb, m, org)
                m["status"] = "completed"
                wb.event(gid, "goal_completed")
                if "coreScope" in data and wb.delegation.core.retain is not None:
                    # Persist completion first. A crash must never replay a learning write.
                    wb.save(m)
                    for rec in data["history"]:
                        if rec["phase"] == "reviewed":
                            try:
                                rec["learning"] = wb.delegation.core.learn(restore_lease(rec), rec)
                            except Exception:
                                rec["learning"] = "unconfirmed"
                break
            failed = [uid for uid, s in status.items() if s == "failed"]
            ready = failed or [uid for uid, s in status.items() if s == "pending"
                               and all(status[d] == "done" and d not in data["pending"] for d in deps[uid])]
            if not ready and data["pending"]:
                m["status"] = "awaiting_review"
                break
            if not ready:
                raise ValueError("dependencies blocked")
            unit = wb.unit(m, ready[0])
            if unit["run"].get("kind") == "decision":
                if open_or_settle_decision(wb, m, org, ready[0], unit):
                    break
                continue
            m["status"] = "running"
            wave(wb, m, org, ready)
        else:
            raise ValueError("step limit")
    except Exception as exc:
        m["log"].append({"delegationBlocked": str(exc)[:180] if type(exc) is ValueError else type(exc).__name__})
        m["status"] = "blocked"
    if unresolved(data) or set(wb.kstatus(m).values()) & {"unknown", "running"}:
        m["status"] = "needs_reconcile"
    if m["status"] in ("blocked", "completed"):
        org.dissolve(gid, m["status"])
    wb.save(m)
    seal(wb, m, m["status"])


def advance_locked(wb, gid):
    """Also serialize direct Python callers that don't hold the HTTP command lock."""
    from .request_identity import Busy
    with (wb.gdir(gid) / ".delegation.lock").open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Busy("delegation already active") from None
        m = wb.meta(gid)
        if m["delegation"]["history"] and not isinstance(wb.delegation, Ports):
            return  # read-only handoff without injected capabilities
        if m["status"] not in ("completed", "blocked", "rejected", "needs_reconcile"):
            advance(wb, m, wb.org(gid))


def build_port(*, root, deps):
    from .batch2_dispatch import Dispatch
    return Dispatch(root, deps)

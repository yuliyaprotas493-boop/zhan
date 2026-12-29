"""Project verification uses existing receipts and review evidence, never dispatch."""
from dataclasses import asdict

from stage_g.dispatch import manifest
from . import handoff
from .orchestrator import read_json
from .org_bridge import restore_lease, unresolved
from .project_jobs import read_source, MAX_TEXT
from .request_identity import command


def check_receipts(host, meta):
    """An unsigned candidate still needs intact, correctly attributed originals."""
    matched = set()
    for rec in meta["delegation"]["history"]:
        if "bundle" not in rec:
            continue
        key = host.key(restore_lease(rec).appointment.ticket)
        uid = rec["unit_id"]
        if (key["goal_id"], key["unit_id"], key["invocation_id"]) != (
                meta["goalId"], uid, rec["invocation_id"]):
            return False
        host.check_raw_receipt(key, rec["bundle"])
        matched.add((uid, rec["invocation_id"]))
    return all((uid, r["invocationId"]) in matched for uid, r in meta["receipts"].items()
               if r.get("status") == "succeeded")


def evidence_current(host, meta, *, recheck=False):
    """Check the complete reviewed set, including earlier attempts' settlements."""
    if hasattr(host, "changes"):
        recheck = True
    data = meta["delegation"]
    latest = {rec["unit_id"]: rec for rec in data["history"]}
    receipts = meta["receipts"]
    expected = {u["id"] for u in meta["proposal"]["units"]}
    if (not expected or set(latest) != expected or set(receipts) != expected
            or unresolved(data) or data["pending"]):
        return False
    for rec in data["history"]:
        if rec.get("settled") is not True:
            return False
        if recheck and not host.accounted(restore_lease(rec), rec["receiver"]):
            return False
    for uid, rec in latest.items():
        receipt = receipts[uid]
        if (rec["phase"] != "reviewed" or receipt["invocationId"] != rec["invocation_id"]
                or rec["review"]["approved"] is not True
                or rec["review"]["invocation_id"] != rec["invocation_id"]
                or rec["review"]["artifact_digest"] != receipt["artifact_digest"]
                or rec["artifact_digest"] != receipt["artifact_digest"]):
            return False
        if recheck:
            from .local_project import read_only_records
            artifacts, current = manifest(host.workbench.gdir(meta["goalId"]) / "files", rec["outputs"])
            if current != rec["artifact_digest"]:
                return False
            evidence = {}
            with read_only_records():
                verdict = host.review(restore_lease(rec), current, tuple(artifacts),
                                      bundle=rec["bundle"], evidence=evidence)
            if not verdict or asdict(verdict) != rec["review"] or evidence != rec["verification"]:
                return False
    return True


def owner_verify(wb, gid):
    from .orchestrator import write_json
    report = handoff.independent_verify(wb, gid)
    report["ownerRequested"] = True
    write_json(wb.gdir(gid) / "verification-report.json", report)
    return report


def verify(host, gid, *, refresh):
    """Only explicit POST invokes the verifier. GET reads a capsule-bound result."""
    wb = host.workbench
    with command(wb, gid):
        host._check_goal(gid)
        meta = wb.meta(gid)
        capsule = (meta.get("capsule") or {}).get("integrity")
        if refresh and capsule:
            report = owner_verify(wb, gid)
        else:
            report = read_json(wb.gdir(gid) / "verification-report.json", {}) or {}
        if not capsule or report.get("verifiedCapsule") != capsule:
            return dict(verdict="PENDING", task_passed=False, integrity_passed=False,
                        overall="neither_passed", reason="explicit_verification_required")
        result = handoff.split_verdicts(wb, meta, report)
        intact = result["integrity_passed"] and report.get("integrity_passed") is True
        passed = intact and result["task_passed"] and report.get("task_passed") is True
        host._check_goal(gid)
        return dict(verdict="PASS" if passed else "INCOMPLETE" if intact else "FAIL",
                    task_passed=passed, integrity_passed=intact,
                    overall="task_and_integrity_passed" if passed else
                            "integrity_passed_task_not_passed" if intact else "neither_passed",
                    taskVerdict=dict(passed=passed, status=meta["status"]),
                    integrityVerdict=dict(passed=intact))


def delivery(wb, meta):
    """For a single output show that output. For fan-in show the reviewed index."""
    last = meta["proposal"]["units"][-1]["id"]
    artifact, = meta["receipts"][last]["artifacts"]
    content = read_source(wb.gdir(meta["goalId"]) / "files", artifact, MAX_TEXT)
    extra = {}
    if hasattr(wb.project_host, "changes"):
        from .change_set import patches
        host = wb.project_host
        plan = host.plan(meta["proposal"]["units"][0]["run"]["input"]["plan_ref"])
        change = patches(host.project, host.changes.base["inventory"], plan["jobs"])
        extra["change"] = dict(**change, trial=plan["trial"])
        content = change["forward"].encode()
    if artifact["path"].endswith("/COSTS.json"):
        import json
        first = meta["proposal"]["units"][0]["run"]["input"]
        if wb.project_host.plan(first["plan_ref"]).get("report") == "costs":
            extra["costs"] = json.loads(content)
    if artifact["path"].endswith(("/DUPLICATES.json", "/HANDOVER.json")):
        import json
        first = meta["proposal"]["units"][0]["run"]["input"]
        report = wb.project_host.plan(first["plan_ref"]).get("report")
        handover = report == "handover" and artifact["path"].endswith("/HANDOVER.json")
        if handover or (report == "duplicates" and artifact["path"].endswith("/DUPLICATES.json")):
            if handover:
                extra["handover"] = json.loads(content)
            result = json.loads(extra["handover"]["DUPLICATES.json"] if handover else content)
            extra["duplicates"] = dict(files=result["filesChecked"], groups=len(result["groups"]),
                                       names=[[name.rsplit("/", 1)[-1] for name in group]
                                              for group in result["groups"]],
                                       copies=sum(len(group)-1 for group in result["groups"]))
    return dict(path=artifact["path"], text=content.decode("utf-8"), **extra,
                present=True, review="交付时独审已通过，尚无用户签收记录")

"""Read-only overlap between verified text edits and still-authorized file groups.

A pinned grant is not evidence that anyone used a hint or that it improved a result.
Never export names, excerpts, prior task identifiers or the signed evidence itself.
"""
import json
import re

from batch2_protocol import Refusal
from verification import text_audit
from . import development_learning, engineering, reuse_grant, text_scope, work_order, work_site
from .change_download import _collect
from .change_proof import EVIDENCE_LIMIT
from .local_project import read_only_records
from .orchestrator import read_json
from .project_sources import read_source


def _require(ok):
    if not ok:
        raise Refusal("LEARNING_CHECK_UNAVAILABLE")


def _changed(host, site, meta):
    """Rebuild the entire tested tree, including every unchanged original."""
    manager = host.changes
    plan = host.plan(meta["proposal"]["units"][0]["run"]["input"]["plan_ref"])
    number = site.latest()
    signed, approved = manager.queue.checked_trial(site.mandate, number)
    _require(signed["decision"] == "pass" and approved == plan)
    trial, _ = site.trial(number)
    original = text_scope.checked_originals(manager)
    pairs = _collect(site.source, site.folder / "files", site.goal, site.base["inventory"],
                     plan, meta["receipts"])
    tested = original.copy()
    for name, (before, after) in pairs.items():
        _require(original[name] == before)
        tested[name] = after
    instruction = text_scope.instruction(trial["original"], trial["submission"])
    report = text_audit.audit(instruction, original, tested)
    text_audit.verify(instruction, trial["sources"], trial["outputs"], report)
    proof = read_source(site.private / "trial-requests",
                        dict(path=plan["trial"] + ".evidence", sha256=signed["evidence"]), EVIDENCE_LIMIT)
    _require(json.loads(proof)["rawLogs"][text_scope.LOG].encode() == work_order.encoded(report))
    return set(report["matches"])


def _groups(manager, site):
    pinned = set(work_order.file_comparisons(site.mandate))
    if not pinned:
        return set()
    try:
        current = {row for row in reuse_grant.active(manager) if row[1] in pinned}
        groups = set()
        for goal, revision, _ in current:
            # Reuse the actual checkout gate. It replays the signed delivery,
            # owner choices, review, assignment terms and exact snapshot.
            _require(goal != site.goal and manager.mandate(goal)["team"] == site.mandate["team"])
            groups.add(frozenset(engineering._links(site, revision)))
        if current and current <= set(reuse_grant.active(manager)):
            return groups
    except reuse_grant._ERRORS:
        # Never present a partial denominator when a live source fails verification.
        pass
    return set()


def _counts(changed, groups):
    related = {group for group in groups if changed & group}
    names = set().union(*related)
    return dict(status="compared" if related else "unavailable", changed=len(changed),
                groups=len(related), inside=len(changed & names), unchanged=len(names - changed),
                outside=len(changed - names) if related else 0)


@read_only_records()
def compare(host, goal, body):
    if (type(goal) is not str or not re.fullmatch("g-[0-9a-f]{10}", goal)
            or type(body) is not dict or set(body) != {"capsuleSha256"}
            or type(body["capsuleSha256"]) is not str or not re.fullmatch("[0-9a-f]{64}", body["capsuleSha256"])):
        raise ValueError("invalid learning check")
    manager = getattr(host, "changes", None)
    _require(getattr(manager, "local_text", False) is True and manager.commissioned is True
             and host.rehearsal is False)
    host._check_goal(goal)
    data = host.project.parent
    with work_site.command(data, goal):
        site = work_site.Site(data, goal, accepted=True)
        meta = host.workbench.meta(goal)
        _require(site.folder == host.workbench.gdir(goal) and site.source == host.project
                 and site.ref == manager.ref and site.mandate == manager.mandate(goal)
                 and site.owner_decision() is None
                 and site.scope == host.scope and text_scope.local(site.engineer, site.reviewer)
                 and meta["goalId"] == goal and meta["capsule"]["integrity"] == body["capsuleSha256"])
        record = read_json(site.folder / "acceptance.json")
        expected = development_learning._candidates(host, meta, record, False)
        saved = record["authorExperience"]
        _require(saved.keys() == expected.keys() and all(development_learning._matches(
            manager.registry.get_experience(saved[iid]), spec) for iid, spec in expected.items()))
        changed = _changed(host, site, meta)
        groups = _groups(manager, site)
        site.current()
        development_learning._accepted(host, meta, record, False)
        _require(manager.wb.text_service.available(manager))
        return dict(version=1, goalId=goal, capsuleSha256=body["capsuleSha256"], **_counts(changed, groups))

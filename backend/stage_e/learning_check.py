"""Read-only overlap between verified text edits and still-authorized file groups.

A pinned grant is not evidence that anyone used a hint or that it improved a result.
Never export names, excerpts, prior task identifiers or the signed evidence itself.
"""
from contextlib import contextmanager
from itertools import islice
import json
import re

from batch2_protocol import Refusal
from verification import text_audit
from verification.review_sources import parse, read
from . import development_learning, engineering, reuse_grant, text_scope, work_order, work_site
from .change_download import _collect
from .change_proof import EVIDENCE_LIMIT
from .decision_costs import _reader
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


def _validate(host, goal, body, fields):
    if (type(goal) is not str or not re.fullmatch("g-[0-9a-f]{10}", goal)
            or type(body) is not dict or set(body) != fields
            or not all(type(v) is str and re.fullmatch("[0-9a-f]{64}", v) for v in body.values())):
        raise ValueError("invalid learning check")
    manager = getattr(host, "changes", None)
    _require(getattr(manager, "local_text", False) is True and manager.commissioned is True
             and host.rehearsal is False)
    host._check_goal(goal)


@contextmanager
def _delivery(host, goal):
    manager = host.changes
    data = host.project.parent
    with work_site.command(data, goal):
        site = work_site.Site(data, goal, accepted=True)
        meta = host.workbench.meta(goal)
        _require(site.folder == host.workbench.gdir(goal) and site.source == host.project
                 and site.ref == manager.ref and site.mandate == manager.mandate(goal)
                 and site.owner_decision() is None
                 and site.scope == host.scope and text_scope.local(site.engineer, site.reviewer)
                 and meta["goalId"] == goal)
        record = read_json(site.folder / "acceptance.json")
        yield site, meta, record
        site.current()
        development_learning._accepted(host, meta, record, False)
        _require(manager.wb.text_service.available(manager))


def _edits(host, site, meta, record):
    expected = development_learning._candidates(host, meta, record, False)
    saved = record["authorExperience"]
    _require(saved.keys() == expected.keys() and all(development_learning._matches(
        host.changes.registry.get_experience(saved[iid]), spec) for iid, spec in expected.items()))
    return _changed(host, site, meta)


@read_only_records()
def compare(host, goal, body):
    _validate(host, goal, body, {"capsuleSha256"})
    with _delivery(host, goal) as (site, meta, record):
        _require(meta["capsule"]["integrity"] == body["capsuleSha256"])
        changed = _edits(host, site, meta, record)
        groups = _groups(host.changes, site)
        return dict(version=1, goalId=goal, capsuleSha256=body["capsuleSha256"], **_counts(changed, groups))


def _source(host, goal, body):
    """Reopen one signed group even if no downstream order exists yet."""
    from verification.review_links import check

    manager = host.changes
    with _delivery(host, goal) as (site, meta, _):
        head = reuse_grant._head(manager, goal)
        _require(head and head[0] == body["revision"] and head[3] == 1
                 and meta["capsule"]["integrity"] == body["capsuleSha256"])
        revision, rid, grant, _ = head
        _require(re.fullmatch("[0-9a-f]{64}", rid))
        req = parse(read_source(site.private / "reuse-requests", dict(path=rid + ".json", sha256=rid), 65536))
        _require(req["goal"] == goal and req["grant"] == grant and req["capsule"] == body["capsuleSha256"]
                 and reuse_grant._decision(manager, req, revision, rid) == "enabled")
        # Same owner history, complete trial, closed member assignment and signature as checkout.
        group = frozenset(check(site, req, confirmed=True))
        _require(group == _changed(host, site, meta) and reuse_grant._head(manager, goal) == head)
        return site.mandate["team"], group


def _later(manager, goal, revision):
    """Use intake order, not file times. Never select from caller-supplied goal IDs."""
    # work_order.configuration caps the whole project at 64. Include the
    # source and reject overflow instead of silently truncating the search.
    limit = manager.config["orders"]
    with _reader(manager.wb.root / ".requests.sqlite3") as db:
        rows = db.execute("""SELECT goal, mandate FROM development_orders
            WHERE rowid >= (SELECT rowid FROM development_orders WHERE goal=?)
            ORDER BY rowid DESC LIMIT ?""", (goal, limit + 1)).fetchall()
    _require(rows and rows[-1][0] == goal and len(rows) <= limit)
    for target, ref in rows[:-1]:
        _require(re.fullmatch("g-[0-9a-f]{10}", target) and manager.check() is True)
        receipt = manager.wb.gdir(target) / "acceptance.json"
        try:
            receipt.lstat()
        except FileNotFoundError:
            continue
        # The registered mandate is enough to exclude unrelated jobs. Do not
        # open their delivery, acceptance or mutable workspace metadata.
        mandate = work_site.checked_mandate(manager.wb.root.parent, manager.ref, target, ref)
        if revision not in work_order.file_comparisons(mandate):
            continue
        if parse(read(receipt))["pending"] is not True:
            yield target


def _overlap(group, changed):
    if group <= changed:
        return "complete"
    return "partial" if group & changed else "none"


def _outcome(host, target, revision, team, group):
    with _delivery(host, target) as (site, meta, record):
        _require(site.mandate["team"] == team and revision in work_order.file_comparisons(site.mandate))
        # A damaged edit proof cannot be counted as zero overlap or replaced by
        # an older success. The acceptance itself must still verify on exit.
        try:
            changed = _edits(host, site, meta, record)
        except reuse_grant._ERRORS:
            return "unavailable"
        return _overlap(group, changed)


def _summary(outcomes):
    counts = dict(complete=0, partial=0, none=0, unavailable=0)
    for outcome in islice(outcomes, 5):
        counts[outcome] += 1
    return dict(sampled=sum(counts.values()), **counts)


@read_only_records()
def followup(host, goal, body):
    """On demand only. Never hold a source lock while opening another order."""
    _validate(host, goal, body, {"capsuleSha256", "revision"})
    team, group = _source(host, goal, body)
    targets = _later(host.changes, goal, body["revision"])
    summary = _summary(_outcome(host, target, body["revision"], team, group) for target in targets)
    _require(_source(host, goal, body) == (team, group))
    return dict(version=1, goalId=goal, **body, **summary)

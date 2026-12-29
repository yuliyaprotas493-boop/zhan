"""One optional comparison within a new mandate, with a durable, revocable admission boundary.

No old prose or code goes to the model. A later stop excludes a new use, without
rewriting past records or making a second decision during an audit.
"""
from contextlib import closing
import os

from batch2_protocol import Refusal, digest
from . import development_recall as recall
from .development_intake import _db
from .reuse_grant import _ERRORS, _bound, _decision, _folder, active


def eligible(manager):
    """Bound work at intake. A file is only a signal, not evidence of validity."""
    possible = [(rev,rid) for _,rev,rid in active(manager)
                if len(rid)==64 and all(c in "0123456789abcdef" for c in rid)
                and (_folder(manager)/(rid+".sig")).is_file()]
    if not getattr(manager,"commissioned",False):
        return [rev for rev,_ in possible[:8]]
    if not possible:
        return []
    # A new order cannot inherit an unprocessed signature. The operator will
    # independently replay all signed evidence before disclosing any names.
    try:
        with closing(manager.registry._connect()) as db:
            db.execute("BEGIN")
            return [rev for rev,rid in possible if db.execute("""
                SELECT 1 FROM responsibility_facts f JOIN assignments a USING(assignment_id)
                JOIN experience_reviews r ON r.evidence_fact_id=f.fact_id
                JOIN experiences e ON e.experience_id=r.experience_id
                WHERE f.source_ref=? AND f.source_system='independent-review'
                    AND f.unit_ref='handoff.engineering' AND f.project_id=?
                    AND a.status='ended' AND e.status='confirmed' AND r.decision='confirm'""",
                ("independent-review://engineering-reuse/"+rid,manager.host.scope["project_id"])).fetchone()][:8]
    except _ERRORS:
        return []


def _verify(manager, goal, revision):
    request, current, identifier, enabled = _bound(manager,goal)
    if not enabled or current!=revision:
        raise Refusal("REUSE_NOT_AVAILABLE")
    def approved():
        return _decision(manager,request,current,identifier)=="enabled"
    return recall.projection(manager,goal,request["experience"],authorize=approved)


def _select(manager, mandate, match):
    available = set(mandate["comparisons"])
    matches = []
    for goal, revision, _ in active(manager):
        if revision not in available or goal==mandate["goal"]:
            continue
        try:
            hint = _verify(manager,goal,revision)
        except _ERRORS:
            # The current action is still authorized on its own. Compare in full.
            continue
        if match(hint):
            matches.append((goal,revision,hint))
    return matches[0] if len(matches)==1 else None


def _record(manager, mandate, selected):
    """Linearize a use with the owner's stop and the next task's immutable claim."""
    goal, revision, hint = selected
    gid = mandate["goal"]
    binding = digest(mandate)
    with closing(_db(manager)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        latest = db.execute("SELECT revision,enabled FROM development_reuse WHERE goal=? ORDER BY rowid DESC LIMIT 1",
                            (goal,)).fetchone()
        if latest!=(revision,1):
            return None
        if not manager.current(mandate):
            raise Refusal("INACTIVE_MANDATE")
        # Check the live evidence again after obtaining the grant lock. This
        # verification reads only the already signed, fully closed source job.
        try:
            if _verify(manager,goal,revision)!=hint:
                return None
        except _ERRORS:
            return None
        record=dict(mandate=binding,revision=revision,hint=hint)
        ref=manager.host.store("used-comparison",record)
        db.execute("INSERT INTO development_uses VALUES (?,?,?)",(gid,binding,ref))
        return ref


def _choice(manager, mandate, live, wish, operation, subject, rows, paths, files):
    gid = mandate["goal"]
    def match(hint):
        return recall.match(hint,wish,operation,subject,rows,paths,files)
    with closing(_db(manager)) as db:
        used = db.execute("SELECT mandate,record FROM development_uses WHERE goal=?",(gid,)).fetchone()
    if used is not None:
        binding, ref = used
        if binding!=digest(mandate):
            raise Refusal("CHANGED_COMPARISON")
    else:
        if not live or os.path.lexists(manager.wb.gdir(gid)/"proposal-1-2"):
            return None
        selected = _select(manager,mandate,match)
        if not selected:
            return None
        ref = _record(manager,mandate,selected)
        if not ref:
            return None
    entry = manager.host.resolve(ref)
    if (digest(["used-comparison",entry])!=ref or entry["mandate"]!=digest(mandate)
            or entry["revision"] not in mandate["comparisons"] or not match(entry["hint"])):
        raise Refusal("CHANGED_COMPARISON")
    return entry["hint"]["entry"],ref


def options(manager, mandate, attempt, *, live):
    if attempt!=1 or mandate.get("authorVersion",1)<18 or not mandate.get("comparisons"):
        return {}
    def compare(*args):
        return _choice(manager,mandate,live,*args)
    return {"compare":compare}


def used(manager, mandate, ref):
    """Verify the local decision event without consulting private source history anew."""
    gid = mandate["goal"]
    with closing(_db(manager)) as db:
        row = db.execute("SELECT mandate,record FROM development_uses WHERE goal=?",(gid,)).fetchone()
    if row!=(digest(mandate),ref):
        raise Refusal("CHANGED_COMPARISON")
    record = manager.host.resolve(ref)
    if (digest(["used-comparison",record])!=ref or record["mandate"]!=row[0]
            or record["revision"] not in mandate.get("comparisons",())):
        raise Refusal("CHANGED_COMPARISON")
    return True

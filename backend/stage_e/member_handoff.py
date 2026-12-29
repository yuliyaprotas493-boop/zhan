"""Project only verified custody of accepted work, never authorship or file links."""
from . import work_order


def custody(conn, team, mid, project):
    """Narrow raw-material checks to this term holder's ended read assignments."""
    for role in ("engineering", "knowledge"):
        seat = team["core." + role]
        if seat["available"] and seat["holder"] == mid:
            rows = conn.execute("""
                SELECT f.goal_ref, f.runtime_id, x.experience_id, x.status
                FROM responsibility_facts f JOIN assignments a USING(assignment_id)
                JOIN experiences x ON x.member_id=f.member_id AND x.project_id=f.project_id
                    AND x.model_scope=f.model_id AND x.evidence_json=f.evidence_json
                WHERE f.member_id=? AND f.project_id=? AND f.unit_ref=? AND f.model_id=?
                  AND f.event_type='handoff' AND f.source_system='stage-e'
                  AND f.outcome='accepted' AND f.late=0
                  AND a.status='ended' AND a.ended_at IS NOT NULL
                  AND x.correction_of IS NULL AND x.status IN ('candidate','confirmed')
                GROUP BY f.goal_ref HAVING COUNT(*)=1""",
                (mid, project, "handoff." + role, work_order.ENGINE))
            return {gid: (gid, role, iid, eid, status) for gid, iid, eid, status in rows}
    return {}


def handoffs(host, mid, candidates):
    from . import development_learning, reuse_grant
    from .orchestrator import read_json

    manager = host.changes
    verified = []
    for gid, role, iid, eid, status in candidates:
        try:
            if status == "confirmed":
                # A withdrawn permission leaves the historic verdict in C.
                # Do not open materials to project a stopped comparison.
                head = reuse_grant._head(manager, gid)
                if role != "engineering" or not head or not head[3]:
                    continue
            path = manager.wb.gdir(gid) / "acceptance.json"
            if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
                continue
            record = read_json(path)
            ids = record["authorExperience"]
            if record["pending"] is not False or ids[iid] != eid:
                continue
            meta = manager.wb.meta(gid)
            if meta["goalId"] != gid:
                continue
            # Rebuild the signed submission, trial, actual outputs, settlement,
            # acceptance binding and both C facts with writes disabled.
            expected = development_learning._candidates(host, meta, record, False)
            exp = manager.registry.get_experience(eid)
            if (ids.keys() != expected.keys() or expected[iid]["member_id"] != mid
                    or exp["status"] != status or not development_learning._matches(exp, expected[iid])):
                continue
            grant = None
            if status == "confirmed":
                request, revision, ref, enabled = reuse_grant._bound(manager, gid, expected)
                if (not enabled or request["experience"] != eid or request["author"] != mid
                        or reuse_grant._decision(manager, request, revision, ref, apply=False) != "enabled"):
                    continue
                grant = (gid, revision, ref)
            development_learning._accepted(host, meta, record, False)
            verified.append((dict(goalId=gid, role=role, status=status), grant))
        except reuse_grant._ERRORS:
            continue
    # Recheck permission after checking the other orders as well.
    active = set(reuse_grant.active(manager)) if any(grant for _, grant in verified) else set()
    return [row for row, grant in verified if grant is None or grant in active]

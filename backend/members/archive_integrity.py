"""Validate identity, assignment and evidence links in the isolated archive copy."""
import json
from .common import _json, _MEMBER_STATES
from .store import MemberError, SCHEMA_VERSION


def _require(condition, message="档案内容或关联不一致"):
    if not condition:
        raise MemberError(message)


def _check(db):
    _require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
             and db.execute("PRAGMA foreign_key_check").fetchone() is None, "成员库完整性检查失败")
    _require(db.execute("SELECT value FROM metadata WHERE key='schema_version'").fetchone()
             == (str(SCHEMA_VERSION),), "成员库版本不匹配")


def _validate_links(db):
    _check(db)
    # The events are exported in creation order. Validate state continuity without
    # treating a restored historical appointment as current execution authority.
    statuses = {}
    for mid, kind, content in db.execute("SELECT member_id,event_type,detail_json FROM member_events ORDER BY rowid"):
        if kind == "created":
            statuses[mid] = "candidate"
        elif kind in _MEMBER_STATES:
            statuses[mid] = kind
        elif kind == "archive_imported":
            statuses[mid] = json.loads(content)["status"]
    _require(statuses == dict(db.execute("SELECT member_id,status FROM members")))
    for query in (
        """SELECT 1 FROM member_events e JOIN json_each(e.detail_json) v
             LEFT JOIN assignments a ON a.assignment_id=v.value
           WHERE v.key IN ('assignment_id','from_assignment','to_assignment')
             AND (a.member_id IS NOT e.member_id OR (e.event_type='office_change'
                  AND a.seat_id IS NOT json_extract(e.detail_json,'$.seat')))""",
        """SELECT 1 FROM responsibility_facts f LEFT JOIN responsibility_facts r
             ON r.source_ref=f.source_ref AND r.source_system=f.source_system AND r.event_type='receipt'
           WHERE f.event_type='first_action' AND f.source_system IN ('stage-e','orca')
             AND (r.assignment_id IS NOT f.assignment_id OR r.member_id IS NOT f.member_id
                  OR r.evidence_json IS NOT f.evidence_json OR r.outcome IS NOT f.outcome)""",
        """SELECT 1 FROM members m LEFT JOIN member_events e ON e.member_id=m.member_id
           AND e.event_type='created' GROUP BY m.member_id HAVING count(e.event_id)!=1 OR min(e.at)!=m.created_at""",
        """SELECT 1 FROM responsibility_facts f JOIN assignments a USING(assignment_id)
           WHERE a.member_id!=f.member_id OR a.project_id!=f.project_id
           OR (a.goal_ref IS NOT NULL AND a.goal_ref IS NOT f.goal_ref)
           OR (a.unit_ref IS NOT NULL AND a.unit_ref IS NOT f.unit_ref)""",
        """SELECT 1 FROM experiences e JOIN members m USING(member_id)
           LEFT JOIN experiences p ON p.experience_id=e.correction_of
           WHERE m.member_kind!='formal' OR p.member_id!=e.member_id OR p.project_id!=e.project_id
           OR (e.status='confirmed' AND NOT EXISTS (SELECT 1 FROM experience_reviews r
               WHERE r.experience_id=e.experience_id AND r.decision='confirm'))""",
        """SELECT 1 FROM experience_reviews r JOIN experiences e USING(experience_id)
           LEFT JOIN responsibility_facts f ON f.fact_id=r.evidence_fact_id
           WHERE f.fact_id IS NULL OR f.event_type!='review' OR f.source_system!='independent-review'
           OR f.member_id!=r.reviewer_member_id OR f.project_id!=e.project_id OR f.member_id=e.member_id
           OR (r.decision!='retract' AND f.outcome!='accepted')
           OR (r.decision!='correct' AND json_extract(f.detail_json,'$.candidate_ref')
               IS NOT 'experience://'||r.experience_id)""",
    ):
        _require(db.execute(query).fetchone() is None)
    evidence = set()
    for table in ("responsibility_facts", "experiences"):
        for mid, pid, refs in db.execute(f"SELECT member_id,project_id,evidence_json FROM {table}"):
            for ref in json.loads(refs):
                key = (mid, pid, _json(ref))
                if table == "experiences":
                    _require(key in evidence)
                else:
                    evidence.add(key)

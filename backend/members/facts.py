from __future__ import annotations
from .common import (
    Iterable, MemberError, NotEligible, _EVENT_TYPES, _SOURCE_SYSTEMS, _identifier, _json, _json_read, _now, _reference, _refs, sqlite3, uuid,
)


class FactsMixin:
    def _check_task_assignment(self, db: sqlite3.Connection, assignment_id: str,
                               project_id: str, goal_ref: str, unit_ref: str | None,
                               *, require_active: bool = False) -> sqlite3.Row:
        row = db.execute("SELECT a.*,m.status AS member_status,m.member_kind FROM assignments a JOIN members m ON m.member_id=a.member_id WHERE a.assignment_id=?",
                         (assignment_id,)).fetchone()
        if not row:
            raise KeyError(assignment_id)
        if row["project_id"] != project_id or row["goal_ref"] not in (None, goal_ref):
            raise NotEligible("assignment does not cover this project and goal")
        if row["unit_ref"] not in (None, unit_ref):
            raise NotEligible("assignment does not cover this work unit")
        if row["member_status"] != "active":
            raise NotEligible("member is not active")
        if require_active and row["status"] != "active":
            raise NotEligible("assignment is not active")
        return row

    def record_task_fact(self, assignment_id: str, *, project_id: str, goal_ref: str,
                         unit_ref: str | None, event_type: str, source_system: str,
                         source_ref: str, evidence: Iterable[dict], outcome: str | None = None,
                         runtime_id: str | None = None, model_id: str | None = None,
                         occurred_at: float | None = None, fence: int | None = None,
                         late: bool = False, related_member_id: str | None = None,
                         details: dict | None = None) -> dict:
        """Link one existing task fact; do not copy the task ledger or receipt body."""
        project_id = _identifier(project_id, "project id")
        goal_ref = _identifier(goal_ref, "goal ref")
        unit_ref = _identifier(unit_ref, "unit ref") if unit_ref else None
        source_ref = _reference(source_ref, "source ref")
        if source_system not in _SOURCE_SYSTEMS:
            raise MemberError("unsupported fact source")
        if source_system == "member-self-report":
            raise MemberError("member self-report is not task evidence")
        if event_type not in _EVENT_TYPES:
            raise MemberError("unsupported responsibility fact type")
        if event_type in {"first_action", "receipt", "attempt"} and source_system in {"stage-e", "orca"}:
            raise MemberError("execution facts must use the verified receipt API")
        if event_type in {"first_action", "receipt", "contribution", "review"} and source_system == "host":
            raise MemberError("this fact requires an execution or independent-review source")
        refs = _refs(evidence)
        if outcome is not None and (not isinstance(outcome, str) or len(outcome) > 80):
            raise MemberError("invalid outcome label")
        if runtime_id:
            runtime_id = _identifier(runtime_id, "runtime id")
        if model_id:
            model_id = _identifier(model_id, "model id")
        if related_member_id:
            related_member_id = _identifier(related_member_id, "related member id")
        if details is not None and not isinstance(details, dict):
            raise MemberError("details must be an object")
        event_ts = None if occurred_at is None else float(occurred_at)
        recorded = _now()
        fact_id = "fact_" + uuid.uuid4().hex
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            prior_rows = db.execute(
                "SELECT * FROM responsibility_facts WHERE source_system=? AND source_ref=?",
                (source_system, source_ref),
            ).fetchall()
            for prior_row in prior_rows:
                prior = self._fact(prior_row)
                same_attribution = (
                    prior["assignment_id"] == assignment_id
                    and prior["project_id"] == project_id
                    and prior["goal_ref"] == goal_ref
                    and prior["unit_ref"] == unit_ref
                    and prior["evidence"] == refs
                    and prior["outcome"] == outcome
                    and prior["runtime_id"] == runtime_id
                    and prior["model_id"] == model_id
                    and prior["fence"] == fence
                    and prior["late"] == late
                    and prior["related_member_id"] == related_member_id
                )
                if not same_attribution or (event_ts is not None and prior["occurred_at"] != event_ts):
                    raise MemberError("source reference was reused for different responsibility facts")
                if prior["event_type"] == event_type:
                    if prior["details"] != (details or {}):
                        raise MemberError("idempotency key was reused for different fact details")
                    db.commit()
                    return prior
                if {prior["event_type"], event_type} != {"first_action", "receipt"}:
                    raise MemberError("source reference is already bound to another fact type")
            assignment = self._check_task_assignment(
                db, assignment_id, project_id, goal_ref, unit_ref, require_active=True)
            if related_member_id and not db.execute("SELECT 1 FROM members WHERE member_id=?", (related_member_id,)).fetchone():
                raise KeyError(related_member_id)
            ts = _now() if event_ts is None else event_ts
            db.execute("INSERT INTO responsibility_facts(fact_id,assignment_id,member_id,project_id,goal_ref,unit_ref,runtime_id,model_id,event_type,source_system,source_ref,evidence_json,outcome,occurred_at,recorded_at,fence,late,related_member_id,detail_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (fact_id, assignment_id, assignment["member_id"], project_id, goal_ref, unit_ref,
                        runtime_id, model_id, event_type, source_system, source_ref, _json(refs), outcome,
                        ts, recorded, fence, 1 if late else 0, related_member_id, _json(details or {})))
            db.commit()
        except sqlite3.IntegrityError as exc:
            db.rollback()
            if "UNIQUE constraint failed" in str(exc):
                existing = db.execute("SELECT * FROM responsibility_facts WHERE source_system=? AND source_ref=? AND event_type=?",
                                      (source_system, source_ref, event_type)).fetchone()
                if existing:
                    prior = self._fact(existing)
                    if (prior["assignment_id"] != assignment_id or prior["project_id"] != project_id
                            or prior["goal_ref"] != goal_ref or prior["unit_ref"] != unit_ref
                            or prior["evidence"] != refs or prior["outcome"] != outcome
                            or prior["runtime_id"] != runtime_id or prior["model_id"] != model_id
                            or prior["fence"] != fence or prior["late"] != late
                            or prior["related_member_id"] != related_member_id
                            or (event_ts is not None and prior["occurred_at"] != event_ts)
                            or prior["details"] != (details or {})):
                        raise MemberError("idempotency key was reused for a different responsibility fact")
                    return prior
            raise MemberError("could not persist responsibility fact") from exc
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return self.get_fact(fact_id)

    def get_fact(self, fact_id: str) -> dict:
        fact_id = _identifier(fact_id, "fact id")
        db = self._connect()
        try:
            row = db.execute("SELECT * FROM responsibility_facts WHERE fact_id=?", (fact_id,)).fetchone()
            if not row:
                raise KeyError(fact_id)
            return self._fact(row)
        finally:
            db.close()

    def task_facts(self, project_id: str, goal_ref: str, *, unit_ref: str | None = None) -> list[dict]:
        project_id = _identifier(project_id, "project id")
        goal_ref = _identifier(goal_ref, "goal ref")
        if unit_ref:
            unit_ref = _identifier(unit_ref, "unit ref")
        db = self._connect()
        try:
            rows = db.execute("SELECT * FROM responsibility_facts WHERE project_id=? AND goal_ref=? AND (? IS NULL OR unit_ref=?) ORDER BY occurred_at,recorded_at,fact_id",
                              (project_id, goal_ref, unit_ref, unit_ref)).fetchall()
            return [self._fact(r) for r in rows]
        finally:
            db.close()

    def _active_assignment(self, db: sqlite3.Connection, assignment_id: str, member_id: str,
                           project_id: str, goal_ref: str, unit_ref: str, now: float) -> sqlite3.Row:
        a = self._check_task_assignment(db, assignment_id, project_id, goal_ref, unit_ref, require_active=True)
        if a["member_id"] != member_id:
            raise NotEligible("assignment belongs to another member")
        if not ("execute" in _json_read(a["scope_json"], []) or "write" in _json_read(a["scope_json"], [])):
            raise NotEligible("assignment scope does not allow execution")
        return a

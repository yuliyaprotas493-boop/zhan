from __future__ import annotations
from .common import (
    MemberError, _identifier, _json_read, _now,
)


class ProjectionMixin:
    def history(self, member_id: str, project_id: str, *, goal_ref: str | None = None) -> list[dict]:
        member_id = _identifier(member_id, "member id")
        project_id = _identifier(project_id, "project id")
        if goal_ref:
            goal_ref = _identifier(goal_ref, "goal ref")
        db = self._connect()
        try:
            rows = db.execute("SELECT * FROM responsibility_facts WHERE member_id=? AND project_id=? AND (? IS NULL OR goal_ref=?) ORDER BY occurred_at,recorded_at,fact_id",
                              (member_id, project_id, goal_ref, goal_ref)).fetchall()
            return [self._fact(r) for r in rows]
        finally:
            db.close()

    def project_facts(self, member_id: str, project_id: str, *, goal_ref: str | None = None) -> dict:
        """Read-only member projection assembled from assignment, lease and fact references."""
        member_id = _identifier(member_id, "member id")
        project_id = _identifier(project_id, "project id")
        if goal_ref:
            goal_ref = _identifier(goal_ref, "goal ref")
        member = self.get_member(member_id)
        db = self._connect()
        try:
            args: tuple = (member_id, project_id, goal_ref, goal_ref)
            assignments = db.execute("SELECT * FROM assignments WHERE member_id=? AND project_id=? AND status IN ('active','paused','handed_off','ended','revoked') AND (? IS NULL OR goal_ref=?) ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'paused' THEN 1 WHEN 'handed_off' THEN 2 WHEN 'ended' THEN 3 ELSE 4 END,created_at DESC,assignment_id DESC",
                                     args).fetchall()
            leases = db.execute("SELECT * FROM leases WHERE member_id=? AND project_id=? AND state='active' AND expires_at>? AND (? IS NULL OR goal_ref=?) ORDER BY acquired_at DESC,fence DESC",
                                (member_id, project_id, _now(), goal_ref, goal_ref)).fetchall()
            facts_rows = db.execute("SELECT * FROM responsibility_facts WHERE member_id=? AND project_id=? AND (? IS NULL OR goal_ref=?) ORDER BY recorded_at,fact_id",
                                    args).fetchall()
            all_facts = [self._fact(r) for r in facts_rows]
            active_lease = leases[0] if leases else None
            current_assignment = assignments[0] if assignments else None
            if active_lease:
                current_assignment = next((a for a in assignments if a["assignment_id"] == active_lease["assignment_id"]), current_assignment)
            first = next((f for f in all_facts if f["event_type"] == "first_action"), None)
            receipts = [f for f in all_facts if f["event_type"] == "receipt"]
            blocker = None
            opened = [f for f in all_facts if f["event_type"] == "blocker_opened"]
            resolved_refs = {f["source_ref"] for f in all_facts if f["event_type"] == "blocker_resolved"}
            for f in reversed(opened):
                if f["source_ref"] not in resolved_refs:
                    blocker = f
                    break
            handoff = next((f for f in reversed(all_facts) if f["event_type"] == "handoff"), None)
            experiences = self.list_experiences(member_id, project_id, model_id=(active_lease["model_id"] if active_lease else None))
            return {
                "schema": "zhan.member-facts/v1", "member_id": member_id,
                "display_name": member["display_name"], "member_kind": member["kind"],
                "member_status": member["status"], "project_id": project_id,
                "goal_ref": goal_ref,
                "current_task": ({"goal_ref": active_lease["goal_ref"], "unit_ref": active_lease["unit_ref"],
                                  "assignment_id": active_lease["assignment_id"]} if active_lease else
                                 ({"goal_ref": current_assignment["goal_ref"], "unit_ref": current_assignment["unit_ref"],
                                   "assignment_id": current_assignment["assignment_id"]}
                                  if current_assignment and current_assignment["status"] in {"active", "paused"} else None)),
                "current_control": ({"runtime_id": active_lease["runtime_id"], "model_id": active_lease["model_id"],
                                     "fence": active_lease["fence"], "expires_at": active_lease["expires_at"]}
                                    if active_lease else None),
                "first_actual_action": ({k: first[k] for k in ("fact_id", "goal_ref", "unit_ref", "source_ref", "evidence", "occurred_at")} if first else None),
                "recent_receipt": ({k: receipts[-1][k] for k in ("fact_id", "source_ref", "evidence", "outcome", "occurred_at", "late", "runtime_id", "model_id", "fence")} if receipts else None),
                "blocker": ({k: blocker[k] for k in ("fact_id", "source_ref", "evidence", "outcome", "occurred_at")} if blocker else None),
                "handoff": ({k: handoff[k] for k in ("fact_id", "source_ref", "related_member_id", "details", "occurred_at")} if handoff else None),
                "experiences": experiences,
                "responsibility_fact_refs": [{"fact_id": f["fact_id"], "event_type": f["event_type"],
                                               "source_ref": f["source_ref"], "late": f["late"]}
                                              for f in all_facts],
                "assignment": self._assignment(current_assignment) if current_assignment else None,
            }
        finally:
            db.close()

    def reclaim_temporary(self, member_id: str, *, actor_ref: str = "scheduler",
                          now: float | None = None) -> dict:
        """Scrub ephemeral profile/experience while retaining responsibility references."""
        member_id = _identifier(member_id, "member id")
        actor_ref = _identifier(actor_ref, "actor ref")
        ts = _now() if now is None else float(now)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            member = db.execute("SELECT member_kind,status FROM members WHERE member_id=?", (member_id,)).fetchone()
            if not member:
                raise KeyError(member_id)
            if member["member_kind"] != "temporary":
                raise MemberError("only temporary members can be reclaimed")
            if member["status"] == "reclaimed":
                db.commit()
                return self.get_member(member_id)
            db.execute("UPDATE leases SET state='revoked',token_hash=NULL,updated_at=? WHERE member_id=? AND state='active'", (ts, member_id))
            db.execute("UPDATE lease_history SET state='revoked',ended_at=? WHERE member_id=? AND state='active'", (ts, member_id))
            db.execute("UPDATE assignments SET status='ended',ended_at=? WHERE member_id=? AND status IN ('active','paused')", (ts, member_id))
            db.execute("UPDATE assignments SET scope_json='[]' WHERE member_id=?", (member_id,))
            db.execute("UPDATE leases SET token_hash=NULL,runtime_id='[reclaimed]',model_id='[reclaimed]' WHERE member_id=?", (member_id,))
            db.execute("UPDATE lease_history SET runtime_id='[reclaimed]',model_id='[reclaimed]' WHERE member_id=?", (member_id,))
            db.execute("UPDATE responsibility_facts SET runtime_id=NULL,detail_json='{}' WHERE member_id=?", (member_id,))
            db.execute("UPDATE member_events SET detail_json='{}' WHERE member_id=?", (member_id,))
            db.execute("DELETE FROM experiences WHERE member_id=?", (member_id,))
            db.execute("UPDATE members SET display_name='[reclaimed]',purpose='',profile_json='{}',status='reclaimed',updated_at=?,version=version+1 WHERE member_id=?",
                       (ts, member_id))
            self._event(db, member_id, "reclaimed", actor_ref, None, ts)
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return self.get_member(member_id)

    def member_events(self, member_id: str) -> list[dict]:
        member_id = _identifier(member_id, "member id")
        db = self._connect()
        try:
            rows = db.execute("SELECT * FROM member_events WHERE member_id=? ORDER BY at,event_id", (member_id,)).fetchall()
            return [{"event_id": r["event_id"], "member_id": r["member_id"],
                     "event_type": r["event_type"], "actor_ref": r["actor_ref"],
                     "source_ref": r["source_ref"], "at": r["at"],
                     "details": _json_read(r["detail_json"], {})} for r in rows]
        finally:
            db.close()

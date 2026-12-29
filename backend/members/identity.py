from __future__ import annotations
from .constitution import check_office
from .common import (
    Iterable, MemberError, NotEligible, _MEMBER_PREFIX, _identifier, _json, _json_read, _now, _scope, sqlite3, uuid,
)


class IdentityMixin:
    def create_member(self, display_name: str, purpose: str, *, kind: str = "formal",
                      cohort_id: str | None = None, parent_member_id: str | None = None,
                      profile: dict | None = None, member_id: str | None = None,
                      actor_ref: str = "host", now: float | None = None) -> dict:
        if kind not in ("formal", "temporary"):
            raise MemberError("member kind must be formal or temporary")
        if kind == "temporary" and not cohort_id:
            raise MemberError("temporary members require a cohort id")
        if kind == "formal" and cohort_id:
            raise MemberError("formal members cannot belong to a temporary cohort")
        member_id = _identifier(member_id or (_MEMBER_PREFIX + uuid.uuid4().hex), "member id")
        if not member_id.startswith(_MEMBER_PREFIX):
            raise MemberError("member id must use the mem_ prefix")
        if not isinstance(display_name, str) or not display_name.strip() or len(display_name) > 160:
            raise MemberError("display name is required")
        if not isinstance(purpose, str) or len(purpose) > 2000:
            raise MemberError("purpose is too long")
        if profile is not None and not isinstance(profile, dict):
            raise MemberError("profile must be an object")
        if parent_member_id:
            parent_member_id = _identifier(parent_member_id, "parent member id")
        actor_ref = _identifier(actor_ref, "actor ref")
        ts = _now() if now is None else float(now)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            if parent_member_id and not db.execute("SELECT 1 FROM members WHERE member_id=?", (parent_member_id,)).fetchone():
                raise MemberError("parent member not found")
            self._insert_member(db, member_id, kind, display_name, purpose, cohort_id, parent_member_id,
                                profile, actor_ref, ts)
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return self.get_member(member_id)

    def _insert_member(self, db, member_id, kind, display_name, purpose, cohort_id,
                       parent_member_id, profile, actor_ref, ts):
        db.execute("INSERT INTO members(member_id,member_kind,display_name,purpose,status,cohort_id,parent_member_id,profile_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (member_id, kind, display_name.strip(), purpose, "candidate", cohort_id,
                    parent_member_id, _json(profile or {}), ts, ts))
        self._event(db, member_id, "created", actor_ref, None, ts, {"kind": kind})

    def get_member(self, member_id: str) -> dict:
        member_id = _identifier(member_id, "member id")
        db = self._connect()
        try:
            row = db.execute("SELECT * FROM members WHERE member_id=?", (member_id,)).fetchone()
            if not row:
                raise KeyError(member_id)
            return self._member(row)
        finally:
            db.close()

    def _transition_member(self, member_id: str, target: str, actor_ref: str,
                           reason_ref: str | None, now: float | None) -> dict:
        member_id = _identifier(member_id, "member id")
        actor_ref = _identifier(actor_ref, "actor ref")
        if reason_ref:
            reason_ref = _identifier(reason_ref, "reason ref")
        ts = _now() if now is None else float(now)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            self._set_status(db, member_id, target, actor_ref, reason_ref, ts)
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return self.get_member(member_id)

    def _set_status(self, db, member_id, target, actor_ref, reason_ref, ts):
        allowed = {
            "active": {"candidate", "dormant", "paused"},
            "dormant": {"active", "paused"},
            "paused": {"active", "dormant", "candidate"},
            "retired": {"candidate", "active", "dormant", "paused"},
        }
        row = db.execute("SELECT status,member_kind FROM members WHERE member_id=?", (member_id,)).fetchone()
        if not row:
            raise KeyError(member_id)
        if target not in allowed or row["status"] not in allowed[target]:
            raise MemberError(f"invalid member transition {row['status']} -> {target}")
        if target in ("dormant", "paused", "retired"):
            db.execute("UPDATE leases SET state='revoked',token_hash=NULL,updated_at=? WHERE member_id=? AND state='active'",
                       (ts, member_id))
            db.execute("UPDATE lease_history SET state='revoked',ended_at=? WHERE member_id=? AND state='active'",
                       (ts, member_id))
        if target == "retired":
            db.execute("UPDATE assignments SET status='revoked',ended_at=? WHERE member_id=? AND status IN ('active','paused')", (ts, member_id))
        db.execute("UPDATE members SET status=?,updated_at=?,version=version+1 WHERE member_id=?", (target, ts, member_id))
        self._event(db, member_id, target, actor_ref, reason_ref, ts)

    def activate_member(self, member_id: str, *, actor_ref: str = "host", reason_ref: str | None = None, now: float | None = None) -> dict:
        return self._transition_member(member_id, "active", actor_ref, reason_ref, now)

    def sleep_member(self, member_id: str, *, actor_ref: str = "host", reason_ref: str | None = None, now: float | None = None) -> dict:
        return self._transition_member(member_id, "dormant", actor_ref, reason_ref, now)

    def resume_member(self, member_id: str, *, actor_ref: str = "host", reason_ref: str | None = None, now: float | None = None) -> dict:
        return self._transition_member(member_id, "active", actor_ref, reason_ref, now)

    def pause_member(self, member_id: str, *, actor_ref: str = "host", reason_ref: str | None = None, now: float | None = None) -> dict:
        return self._transition_member(member_id, "paused", actor_ref, reason_ref, now)

    def retire_member(self, member_id: str, *, actor_ref: str = "host", reason_ref: str | None = None, now: float | None = None) -> dict:
        return self._transition_member(member_id, "retired", actor_ref, reason_ref, now)

    def create_seat(self, seat_id: str, label: str, purpose: str = "", *, now: float | None = None) -> dict:
        seat_id = _identifier(seat_id, "seat id")
        if not label or len(label) > 160 or len(purpose) > 2000:
            raise MemberError("invalid seat label or purpose")
        ts = _now() if now is None else float(now)
        db = self._connect()
        try:
            db.execute("INSERT INTO seats VALUES(?,?,?,?,?)", (seat_id, label, purpose, "active", ts))
        except sqlite3.IntegrityError as exc:
            raise MemberError("seat already exists") from exc
        finally:
            db.close()
        return {"seat_id": seat_id, "label": label, "purpose": purpose, "status": "active", "created_at": ts}

    def _new_assignment(self, db: sqlite3.Connection, member_id: str, project_id: str,
                        goal_ref: str | None, unit_ref: str | None, authority_ref: str,
                        scope: list[str], seat_id: str | None, predecessor_id: str | None,
                        ts: float) -> str:
        check_office(db, member_id, seat_id, project_id, goal_ref, unit_ref, scope)
        a_id = "asgn_" + uuid.uuid4().hex
        db.execute("INSERT INTO assignments(assignment_id,member_id,seat_id,project_id,goal_ref,unit_ref,authority_ref,scope_json,status,predecessor_id,created_at,started_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (a_id, member_id, seat_id, project_id, goal_ref, unit_ref, authority_ref,
                    _json(scope), "active", predecessor_id, ts, ts))
        return a_id

    def appoint(self, member_id: str, seat_id: str, project_id: str, *, goal_ref: str | None = None,
                unit_ref: str | None = None, authority_ref: str, scope: Iterable[str] = ("read", "execute"),
                actor_ref: str = "host", now: float | None = None) -> dict:
        member_id = _identifier(member_id, "member id")
        seat_id = _identifier(seat_id, "seat id")
        project_id = _identifier(project_id, "project id")
        authority_ref = _identifier(authority_ref, "authority ref")
        actor_ref = _identifier(actor_ref, "actor ref")
        goal_ref = _identifier(goal_ref, "goal ref") if goal_ref else None
        unit_ref = _identifier(unit_ref, "unit ref") if unit_ref else None
        scopes = _scope(scope)
        ts = _now() if now is None else float(now)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            member = db.execute("SELECT status FROM members WHERE member_id=?", (member_id,)).fetchone()
            seat = db.execute("SELECT status FROM seats WHERE seat_id=?", (seat_id,)).fetchone()
            if not member or member["status"] != "active":
                raise NotEligible("member must be active before appointment")
            if not seat or seat["status"] != "active":
                raise NotEligible("seat is not active")
            conflict = db.execute("SELECT assignment_id FROM assignments WHERE seat_id=? AND status='active' AND (project_id=? OR goal_ref IS NULL OR ? IS NULL)",
                                  (seat_id, project_id, goal_ref)).fetchone()
            if conflict:
                raise MemberError("seat already has an overlapping active appointment")
            assignment_id = self._new_assignment(db, member_id, project_id, goal_ref, unit_ref,
                                                 authority_ref, scopes, seat_id, None, ts)
            self._event(db, member_id, "appointed", actor_ref, authority_ref, ts,
                        {"assignment_id": assignment_id, "seat_id": seat_id, "project_id": project_id})
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return self.get_assignment(assignment_id)

    def assign_task(self, member_id: str, project_id: str, goal_ref: str, *,
                    authority_ref: str, unit_ref: str | None = None,
                    scope: Iterable[str] = ("read", "execute"), seat_id: str | None = None,
                    actor_ref: str = "host", now: float | None = None) -> dict:
        member_id = _identifier(member_id, "member id")
        project_id = _identifier(project_id, "project id")
        goal_ref = _identifier(goal_ref, "goal ref")
        authority_ref = _identifier(authority_ref, "authority ref")
        actor_ref = _identifier(actor_ref, "actor ref")
        unit_ref = _identifier(unit_ref, "unit ref") if unit_ref else None
        seat_id = _identifier(seat_id, "seat id") if seat_id else None
        scopes = _scope(scope)
        ts = _now() if now is None else float(now)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            member = db.execute("SELECT status FROM members WHERE member_id=?", (member_id,)).fetchone()
            if not member or member["status"] != "active":
                raise NotEligible("member must be active before task assignment")
            if seat_id:
                seat = db.execute("SELECT status FROM seats WHERE seat_id=?", (seat_id,)).fetchone()
                if not seat or seat["status"] != "active":
                    raise NotEligible("seat is not active")
            assignment_id = self._new_assignment(db, member_id, project_id, goal_ref, unit_ref,
                                                 authority_ref, scopes, seat_id, None, ts)
            self._event(db, member_id, "task_assigned", actor_ref, authority_ref, ts,
                        {"assignment_id": assignment_id, "project_id": project_id, "goal_ref": goal_ref})
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return self.get_assignment(assignment_id)

    def get_assignment(self, assignment_id: str) -> dict:
        assignment_id = _identifier(assignment_id, "assignment id")
        db = self._connect()
        try:
            row = db.execute("SELECT * FROM assignments WHERE assignment_id=?", (assignment_id,)).fetchone()
            if not row:
                raise KeyError(assignment_id)
            return self._assignment(row)
        finally:
            db.close()

    @staticmethod
    def _assignment(row: sqlite3.Row) -> dict:
        return {"assignment_id": row["assignment_id"], "member_id": row["member_id"],
                "seat_id": row["seat_id"], "project_id": row["project_id"],
                "goal_ref": row["goal_ref"], "unit_ref": row["unit_ref"],
                "authority_ref": row["authority_ref"], "scope": _json_read(row["scope_json"], []),
                "status": row["status"], "predecessor_id": row["predecessor_id"],
                "created_at": row["created_at"], "started_at": row["started_at"],
                "ended_at": row["ended_at"]}

    def change_seat(self, assignment_id: str, new_seat_id: str, *, authority_ref: str,
                    actor_ref: str = "host", now: float | None = None) -> dict:
        """End one appointment and create the replacement in a single transaction."""
        assignment_id = _identifier(assignment_id, "assignment id")
        new_seat_id = _identifier(new_seat_id, "seat id")
        authority_ref = _identifier(authority_ref, "authority ref")
        actor_ref = _identifier(actor_ref, "actor ref")
        ts = _now() if now is None else float(now)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM assignments WHERE assignment_id=?", (assignment_id,)).fetchone()
            seat = db.execute("SELECT status FROM seats WHERE seat_id=?", (new_seat_id,)).fetchone()
            if not old or old["status"] != "active":
                raise MemberError("active appointment required")
            if not seat or seat["status"] != "active":
                raise NotEligible("new seat is not active")
            if old["member_id"] and db.execute("SELECT status FROM members WHERE member_id=?", (old["member_id"],)).fetchone()[0] != "active":
                raise NotEligible("member must be active")
            conflict = db.execute("SELECT assignment_id FROM assignments WHERE seat_id=? AND status='active' AND (project_id=? OR goal_ref IS NULL OR ? IS NULL)",
                                  (new_seat_id, old["project_id"], old["goal_ref"])).fetchone()
            if conflict:
                raise MemberError("new seat already has an overlapping active appointment")
            self._close_assignment(db, assignment_id, "ended", ts)
            replacement = self._new_assignment(db, old["member_id"], old["project_id"], old["goal_ref"],
                                               old["unit_ref"], authority_ref,
                                               _json_read(old["scope_json"], []), new_seat_id,
                                               assignment_id, ts)
            self._event(db, old["member_id"], "seat_changed", actor_ref, authority_ref, ts,
                        {"from_assignment": assignment_id, "to_assignment": replacement,
                         "from_seat": old["seat_id"], "to_seat": new_seat_id})
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return self.get_assignment(replacement)

    @staticmethod
    def _close_assignment(db, assignment_id, status, ts):
        db.execute("UPDATE assignments SET status=?,ended_at=? WHERE assignment_id=?", (status, ts, assignment_id))
        db.execute("UPDATE leases SET state='revoked',token_hash=NULL,updated_at=? WHERE assignment_id=? AND state='active'", (ts, assignment_id))
        db.execute("UPDATE lease_history SET state='revoked',ended_at=? WHERE assignment_id=? AND state='active'", (ts, assignment_id))

    def end_assignment(self, assignment_id: str, *, actor_ref: str = "host", reason_ref: str,
                       revoked: bool = False, now: float | None = None) -> dict:
        assignment_id = _identifier(assignment_id, "assignment id")
        actor_ref = _identifier(actor_ref, "actor ref")
        reason_ref = _identifier(reason_ref, "reason ref")
        ts = _now() if now is None else float(now)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT member_id,status FROM assignments WHERE assignment_id=?", (assignment_id,)).fetchone()
            if not row:
                raise KeyError(assignment_id)
            if row["status"] != "active":
                raise MemberError("assignment is not active")
            status = "revoked" if revoked else "ended"
            self._close_assignment(db, assignment_id, status, ts)
            self._event(db, row["member_id"], status, actor_ref, reason_ref, ts,
                        {"assignment_id": assignment_id})
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return self.get_assignment(assignment_id)

    def list_members(self, project_id: str, *, goal_ref: str | None = None,
                     seat_id: str | None = None, include_dormant: bool = False,
                     include_temporary: bool = True) -> list[dict]:
        """List only members explicitly assigned to this project or its task."""
        project_id = _identifier(project_id, "project id")
        if goal_ref:
            goal_ref = _identifier(goal_ref, "goal ref")
        if seat_id:
            seat_id = _identifier(seat_id, "seat id")
        states = ("active", "dormant", "paused") if include_dormant else ("active",)
        db = self._connect()
        try:
            rows = db.execute("SELECT DISTINCT m.* FROM members m JOIN assignments a ON a.member_id=m.member_id WHERE a.project_id=? AND a.status IN ('active','paused') AND m.status IN (" + ",".join("?" for _ in states) + ") AND (? IS NULL OR a.goal_ref IS NULL OR a.goal_ref=?) AND (? IS NULL OR a.seat_id=?) AND (?=1 OR m.member_kind='formal') ORDER BY m.created_at,m.member_id",
                              (project_id, *states, goal_ref, goal_ref, seat_id, seat_id, 1 if include_temporary else 0)).fetchall()
            return [self._member(r) for r in rows]
        finally:
            db.close()

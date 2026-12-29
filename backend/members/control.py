from __future__ import annotations
from .common import (
    Iterable, LeaseConflict, MemberError, NotEligible, _identifier, _json, _json_read, _now, _refs, hashlib, hmac, secrets, uuid,
)


class ControlMixin:
    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def acquire_control(self, assignment_id: str, *, project_id: str, goal_ref: str,
                        unit_ref: str, member_id: str, runtime_id: str, model_id: str,
                        ttl_seconds: int = 60, now: float | None = None,
                        binding=None) -> dict:
        """Atomically acquire the sole current control lease for one work unit."""
        project_id = _identifier(project_id, "project id")
        goal_ref = _identifier(goal_ref, "goal ref")
        unit_ref = _identifier(unit_ref, "unit ref")
        member_id = _identifier(member_id, "member id")
        runtime_id = _identifier(runtime_id, "runtime id")
        model_id = _identifier(model_id, "model id")
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 86400:
            raise MemberError("lease TTL must be between 1 and 86400 seconds")
        ts = _now() if now is None else float(now)
        token = secrets.token_urlsafe(32)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            a = self._active_assignment(db, assignment_id, member_id, project_id, goal_ref, unit_ref, ts)
            old = db.execute("SELECT * FROM leases WHERE project_id=? AND goal_ref=? AND unit_ref=?",
                             (project_id, goal_ref, unit_ref)).fetchone()
            if binding:
                if binding["expected_epoch"] != (old["fence"] if old else 0):
                    raise LeaseConflict("stale expected epoch")
                latest = db.execute("SELECT MAX(revision) FROM lease_versions WHERE project_id=? AND goal_ref=?",
                                    (project_id, goal_ref)).fetchone()[0]
                if latest and binding["revision"] < latest:
                    raise LeaseConflict("stale revision")
            if old and old["state"] == "active" and old["expires_at"] > ts:
                raise LeaseConflict("control is already leased")
            prior_fence = old["fence"] if old else 0
            if old and old["state"] == "active":
                db.execute("UPDATE leases SET state='expired',token_hash=NULL,updated_at=? WHERE project_id=? AND goal_ref=? AND unit_ref=?",
                           (ts, project_id, goal_ref, unit_ref))
                db.execute("UPDATE lease_history SET state='expired',ended_at=? WHERE project_id=? AND goal_ref=? AND unit_ref=? AND fence=?",
                           (ts, project_id, goal_ref, unit_ref, old["fence"]))
            fence = prior_fence + 1
            expires = ts + ttl_seconds
            db.execute("INSERT INTO leases VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(project_id,goal_ref,unit_ref) DO UPDATE SET fence=excluded.fence,assignment_id=excluded.assignment_id,member_id=excluded.member_id,runtime_id=excluded.runtime_id,model_id=excluded.model_id,state='active',token_hash=excluded.token_hash,acquired_at=excluded.acquired_at,expires_at=excluded.expires_at,updated_at=excluded.updated_at",
                       (project_id, goal_ref, unit_ref, fence, assignment_id, member_id,
                        runtime_id, model_id, "active", self._token_hash(token), ts, expires, ts))
            db.execute("INSERT INTO lease_history VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (project_id, goal_ref, unit_ref, fence, assignment_id, member_id,
                        runtime_id, model_id, "active", ts, expires, None, None))
            if binding:
                db.execute("INSERT INTO lease_versions VALUES(?,?,?,?,?,?)",
                           (project_id, goal_ref, unit_ref, fence, binding["revision"], binding["assignment_ref"]))
            self._event(db, member_id, "control_acquired", "scheduler", f"lease:{project_id}:{goal_ref}:{unit_ref}:{fence}", ts,
                        {"project_id": project_id, "goal_ref": goal_ref, "unit_ref": unit_ref,
                         "fence": fence, "model_id": model_id})
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return {"project_id": project_id, "goal_ref": goal_ref, "unit_ref": unit_ref,
                "assignment_id": assignment_id, "member_id": member_id,
                "runtime_id": runtime_id, "model_id": model_id, "fence": fence,
                "token": token, "acquired_at": ts, "expires_at": expires}

    def assert_control(self, lease: dict, *, now: float | None = None) -> dict:
        """Re-check ownership immediately before an effect; caller must pass `fence` downstream."""
        required = ("project_id", "goal_ref", "unit_ref", "member_id", "runtime_id", "fence", "token")
        if not isinstance(lease, dict) or any(k not in lease for k in required):
            raise LeaseConflict("complete lease proof required")
        ts = _now() if now is None else float(now)
        db = self._connect()
        try:
            db.execute("BEGIN")
            row = db.execute("SELECT * FROM leases WHERE project_id=? AND goal_ref=? AND unit_ref=?",
                             (lease["project_id"], lease["goal_ref"], lease["unit_ref"])).fetchone()
            if (not row or row["state"] != "active" or row["expires_at"] <= ts
                    or row["fence"] != lease["fence"] or row["member_id"] != lease["member_id"]
                    or row["runtime_id"] != lease["runtime_id"]
                    or not row["token_hash"]
                    or not hmac.compare_digest(row["token_hash"], self._token_hash(lease["token"]))):
                raise LeaseConflict("lease is stale, expired or not current")
            member = db.execute("SELECT status FROM members WHERE member_id=?", (row["member_id"],)).fetchone()
            assignment = db.execute("SELECT status FROM assignments WHERE assignment_id=?", (row["assignment_id"],)).fetchone()
            if not member or member["status"] != "active" or not assignment or assignment["status"] != "active":
                raise LeaseConflict("member or assignment is no longer active")
            return {"member_id": row["member_id"], "runtime_id": row["runtime_id"],
                    "model_id": row["model_id"], "fence": row["fence"],
                    "expires_at": row["expires_at"]}
        finally:
            db.rollback()
            db.close()

    def renew_control(self, lease: dict, *, ttl_seconds: int = 60, now: float | None = None) -> dict:
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 86400:
            raise MemberError("lease TTL must be between 1 and 86400 seconds")
        ts = _now() if now is None else float(now)
        self.assert_control(lease, now=ts)
        expires = ts + ttl_seconds
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute("UPDATE leases SET expires_at=?,updated_at=? WHERE project_id=? AND goal_ref=? AND unit_ref=? AND fence=? AND state='active' AND expires_at>?",
                             (expires, ts, lease["project_id"], lease["goal_ref"], lease["unit_ref"], lease["fence"], ts))
            if cur.rowcount != 1:
                raise LeaseConflict("lease changed while renewing")
            db.execute("UPDATE lease_history SET expires_at=? WHERE project_id=? AND goal_ref=? AND unit_ref=? AND fence=?",
                       (expires, lease["project_id"], lease["goal_ref"], lease["unit_ref"], lease["fence"]))
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return {**lease, "expires_at": expires}

    def return_control(self, lease: dict, *, evidence: Iterable[dict], now: float | None = None) -> dict:
        """Return the lease without deleting responsibility or its history."""
        refs = _refs(evidence)
        ts = _now() if now is None else float(now)
        self.assert_control(lease, now=ts)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute("UPDATE leases SET state='returned',token_hash=NULL,updated_at=? WHERE project_id=? AND goal_ref=? AND unit_ref=? AND fence=? AND state='active' AND expires_at>?",
                             (ts, lease["project_id"], lease["goal_ref"], lease["unit_ref"], lease["fence"], ts))
            if cur.rowcount != 1:
                raise LeaseConflict("lease changed while returning")
            db.execute("UPDATE lease_history SET state='returned',ended_at=? WHERE project_id=? AND goal_ref=? AND unit_ref=? AND fence=?",
                       (ts, lease["project_id"], lease["goal_ref"], lease["unit_ref"], lease["fence"]))
            self._event(db, lease["member_id"], "control_returned", "runtime:" + lease["runtime_id"],
                        f"lease:{lease['project_id']}:{lease['goal_ref']}:{lease['unit_ref']}:{lease['fence']}", ts,
                        {"evidence": refs})
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return {"state": "returned", "fence": lease["fence"], "returned_at": ts}

    def handoff_control(self, old_lease: dict, new_assignment_id: str, *,
                        runtime_id: str, model_id: str, evidence: Iterable[dict],
                        ttl_seconds: int = 60, now: float | None = None,
                        binding=None) -> dict:
        """Atomically fence the previous runtime and give one successor control."""
        refs = _refs(evidence)
        runtime_id = _identifier(runtime_id, "runtime id")
        model_id = _identifier(model_id, "model id")
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 86400:
            raise MemberError("lease TTL must be between 1 and 86400 seconds")
        ts = _now() if now is None else float(now)
        old_identity = self.assert_control(old_lease, now=ts)
        token = secrets.token_urlsafe(32)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT * FROM leases WHERE project_id=? AND goal_ref=? AND unit_ref=?",
                                 (old_lease["project_id"], old_lease["goal_ref"], old_lease["unit_ref"])).fetchone()
            if (not current or current["state"] != "active" or current["fence"] != old_lease["fence"]
                    or current["member_id"] != old_identity["member_id"]
                    or current["runtime_id"] != old_identity["runtime_id"]
                    or not hmac.compare_digest(current["token_hash"] or "", self._token_hash(old_lease["token"]))
                    or current["expires_at"] <= ts):
                raise LeaseConflict("previous controller is no longer current")
            successor = db.execute("SELECT * FROM assignments WHERE assignment_id=?", (new_assignment_id,)).fetchone()
            new_member = db.execute("SELECT status FROM members WHERE member_id=?", (successor["member_id"],)).fetchone() if successor else None
            if (not successor or successor["status"] != "active" or not new_member
                    or new_member["status"] != "active"
                    or successor["project_id"] != old_lease["project_id"]
                    or successor["goal_ref"] not in (None, old_lease["goal_ref"])
                    or successor["unit_ref"] not in (None, old_lease["unit_ref"])
                    or not ({"execute", "write"} & set(_json_read(successor["scope_json"], [])))):
                raise NotEligible("successor must have an active assignment for this exact task")
            old_assignment = current["assignment_id"]
            old_member = current["member_id"]
            new_member_id = successor["member_id"]
            if old_assignment == new_assignment_id:
                raise NotEligible("handoff requires a distinct assignment")
            new_fence = current["fence"] + 1
            expires = ts + ttl_seconds
            db.execute("UPDATE leases SET state='transferred',token_hash=NULL,updated_at=? WHERE project_id=? AND goal_ref=? AND unit_ref=? AND fence=?",
                       (ts, old_lease["project_id"], old_lease["goal_ref"], old_lease["unit_ref"], current["fence"]))
            db.execute("UPDATE lease_history SET state='transferred',ended_at=?,related_member_id=? WHERE project_id=? AND goal_ref=? AND unit_ref=? AND fence=?",
                       (ts, new_member_id, old_lease["project_id"], old_lease["goal_ref"], old_lease["unit_ref"], current["fence"]))
            db.execute("UPDATE assignments SET status='handed_off',ended_at=? WHERE assignment_id=? AND status='active'", (ts, old_assignment))
            db.execute("UPDATE leases SET fence=?,assignment_id=?,member_id=?,runtime_id=?,model_id=?,state='active',token_hash=?,acquired_at=?,expires_at=?,updated_at=? WHERE project_id=? AND goal_ref=? AND unit_ref=?",
                       (new_fence, new_assignment_id, new_member_id, runtime_id, model_id,
                        self._token_hash(token), ts, expires, ts,
                        old_lease["project_id"], old_lease["goal_ref"], old_lease["unit_ref"]))
            db.execute("INSERT INTO lease_history VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (old_lease["project_id"], old_lease["goal_ref"], old_lease["unit_ref"],
                        new_fence, new_assignment_id, new_member_id, runtime_id, model_id,
                        "active", ts, expires, None, old_member))
            if binding:
                db.execute("INSERT INTO lease_versions VALUES(?,?,?,?,?,?)",
                           (current["project_id"], current["goal_ref"], current["unit_ref"],
                            new_fence, binding["revision"], binding["assignment_ref"]))
            handoff_ref = f"lease:{old_lease['project_id']}:{old_lease['goal_ref']}:{old_lease['unit_ref']}:{new_fence}"
            for member_id, assignment_id, runtime, model, related, direction in (
                (old_member, old_assignment, current["runtime_id"], current["model_id"], new_member_id, "outgoing"),
                (new_member_id, new_assignment_id, runtime_id, model_id, old_member, "incoming"),
            ):
                db.execute(
                    "INSERT INTO responsibility_facts(fact_id,assignment_id,member_id,project_id,goal_ref,unit_ref,runtime_id,model_id,event_type,source_system,source_ref,evidence_json,outcome,occurred_at,recorded_at,fence,late,related_member_id,detail_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("fact_" + uuid.uuid4().hex, assignment_id, member_id,
                     old_lease["project_id"], old_lease["goal_ref"], old_lease["unit_ref"],
                     runtime, model, "handoff", "host", handoff_ref + "/" + direction,
                     _json(refs), "transferred", ts, ts, new_fence, 0, related,
                     _json({"direction": direction, "old_fence": current["fence"],
                            "new_fence": new_fence})))
            self._event(db, old_member, "handoff", "host", handoff_ref, ts,
                        {"to_member": new_member_id, "old_fence": current["fence"], "new_fence": new_fence,
                         "evidence": refs})
            self._event(db, new_member_id, "handoff", "host", handoff_ref, ts,
                        {"from_member": old_member, "old_fence": current["fence"], "new_fence": new_fence,
                         "evidence": refs})
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return {"project_id": old_lease["project_id"], "goal_ref": old_lease["goal_ref"],
                "unit_ref": old_lease["unit_ref"], "assignment_id": new_assignment_id,
                "member_id": new_member_id, "runtime_id": runtime_id, "model_id": model_id,
                "fence": new_fence, "token": token, "acquired_at": ts, "expires_at": expires}

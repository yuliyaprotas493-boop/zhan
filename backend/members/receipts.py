from __future__ import annotations
from .common import (
    Iterable, LeaseConflict, MemberError, NotEligible, _SHA256, _identifier, _json, _json_read, _now, _reference, _refs, hashlib, hmac, json, re, uuid,
)


class ReceiptsMixin:
    def record_execution_receipt(self, assignment_id: str, lease: dict, *,
                                 source_system: str, source_ref: str,
                                 receipt_bytes: bytes, evidence: Iterable[dict], outcome: str,
                                 action_label: str | None = None,
                                 occurred_at: float | None = None,
                                 now: float | None = None) -> dict:
        """Atomically link a verified terminal receipt to its current lease."""
        if source_system not in {"stage-e", "orca"}:
            raise MemberError("execution receipt must come from a supported runtime")
        source_ref = _reference(source_ref, "source ref")
        if not isinstance(receipt_bytes, bytes):
            raise MemberError("authoritative receipt bytes are required")
        if source_system == "stage-e":
            match = re.fullmatch(
                r"stage-e://([A-Za-z0-9_.:-]{1,160})/runtime/receipts/([A-Za-z0-9_.:-]{1,160})",
                source_ref)
            if not match:
                raise MemberError("Stage E receipt reference is invalid")
            receipt_goal, invocation = match.groups()
        else:
            match = re.fullmatch(r"orca://resource-receipts/([A-Za-z0-9_.:-]{1,160})", source_ref)
            if not match:
                raise MemberError("Orca receipt reference is invalid")
            receipt_goal, invocation = None, match.group(1)
        try:
            receipt_payload = json.loads(receipt_bytes)
        except (ValueError, UnicodeDecodeError):
            raise MemberError("authoritative receipt JSON is invalid") from None
        if (not isinstance(receipt_payload, dict) or receipt_payload.get("invocationId") != invocation
                or (receipt_goal is not None and receipt_payload.get("goalId") not in (None, receipt_goal))):
            raise MemberError("receipt payload does not match its authoritative reference")
        payload_status = receipt_payload.get("state", receipt_payload.get("status"))
        if (receipt_payload.get("state") is not None and receipt_payload.get("status") is not None
                and receipt_payload["state"] != receipt_payload["status"]):
            raise MemberError("receipt contains contradictory outcome fields")
        if payload_status != outcome:
            raise MemberError("receipt outcome does not match its payload")
        refs = _refs(evidence)
        receipt_hash = hashlib.sha256(receipt_bytes).hexdigest()
        if (len(refs) != 1 or refs[0]["kind"] != "task_receipt"
                or refs[0]["ref"] != source_ref or refs[0]["sha256"] != receipt_hash):
            raise MemberError("receipt evidence does not match the authoritative bytes")
        if outcome not in {"completed", "succeeded", "failed", "unknown", "cancelled"}:
            raise MemberError("unrecognized execution receipt outcome")
        if action_label is not None:
            action_label = _identifier(action_label, "action label")
        assignment_id = _identifier(assignment_id, "assignment id")
        required = ("project_id", "goal_ref", "unit_ref", "member_id", "assignment_id",
                    "runtime_id", "model_id", "fence", "token")
        if not isinstance(lease, dict) or any(key not in lease for key in required):
            raise LeaseConflict("complete current lease proof required")
        project_id = _identifier(lease["project_id"], "project id")
        goal_ref = _identifier(lease["goal_ref"], "goal ref")
        unit_ref = _identifier(lease["unit_ref"], "unit ref")
        member_id = _identifier(lease["member_id"], "member id")
        if receipt_goal is not None and receipt_goal != goal_ref:
            raise MemberError("receipt goal does not match the current assignment")
        if lease["assignment_id"] != assignment_id:
            raise NotEligible("lease proof belongs to another assignment")
        if type(lease["fence"]) is not int or lease["fence"] < 1 or not isinstance(lease["token"], str):
            raise LeaseConflict("invalid lease proof")
        runtime_id = _identifier(lease["runtime_id"], "runtime id")
        model_id = _identifier(lease["model_id"], "model id")
        ts = _now() if now is None else float(now)
        event_ts = ts if occurred_at is None else float(occurred_at)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            prior_rows = db.execute(
                "SELECT * FROM responsibility_facts WHERE source_system=? AND source_ref=?",
                (source_system, source_ref),
            ).fetchall()
            for prior_row in prior_rows:
                prior = self._fact(prior_row)
                if (prior["assignment_id"] != assignment_id or prior["member_id"] != member_id
                        or prior["project_id"] != project_id or prior["goal_ref"] != goal_ref
                        or prior["unit_ref"] != unit_ref or prior["evidence"] != refs
                        or prior["outcome"] != outcome or prior["runtime_id"] != runtime_id
                        or prior["model_id"] != model_id or prior["fence"] != lease["fence"]):
                    raise MemberError("receipt invocation is already attributed to a different execution")
                if prior["event_type"] not in {"first_action", "receipt", "attempt"}:
                    raise MemberError("receipt invocation is already bound to another fact type")
                if occurred_at is not None and prior["occurred_at"] != event_ts:
                    raise MemberError("receipt replay changed its occurrence time")
                if prior["event_type"] in {"receipt", "attempt"}:
                    db.commit()
                    return prior
            current = db.execute(
                "SELECT * FROM leases WHERE project_id=? AND goal_ref=? AND unit_ref=?",
                (project_id, goal_ref, unit_ref),
            ).fetchone()
            if (not current or current["state"] != "active" or current["expires_at"] <= ts
                    or current["assignment_id"] != assignment_id or current["member_id"] != member_id
                    or current["runtime_id"] != runtime_id or current["model_id"] != model_id
                    or current["fence"] != lease["fence"] or not current["token_hash"]
                    or not hmac.compare_digest(current["token_hash"], self._token_hash(lease["token"]))):
                raise LeaseConflict("execution receipt does not hold the current lease")
            assignment = self._check_task_assignment(
                db, assignment_id, project_id, goal_ref, unit_ref, require_active=True)
            if assignment["member_id"] != member_id:
                raise NotEligible("assignment belongs to another member")

            def insert_fact(event_type: str, details: dict) -> str:
                fact_id = "fact_" + uuid.uuid4().hex
                db.execute(
                    "INSERT INTO responsibility_facts(fact_id,assignment_id,member_id,project_id,goal_ref,unit_ref,runtime_id,model_id,event_type,source_system,source_ref,evidence_json,outcome,occurred_at,recorded_at,fence,late,detail_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (fact_id, assignment_id, member_id, project_id, goal_ref, unit_ref,
                     runtime_id, model_id, event_type, source_system, source_ref, _json(refs),
                     outcome, event_ts, ts, lease["fence"], 0, _json(details)),
                )
                return fact_id

            if outcome in {"unknown", "cancelled"}:
                fact_id = insert_fact("attempt", {"lease_state_at_result": "active"})
            else:
                prior_action = db.execute(
                    "SELECT 1 FROM responsibility_facts WHERE assignment_id=? AND event_type='first_action' LIMIT 1",
                    (assignment_id,),
                ).fetchone()
                if not prior_action:
                    insert_fact("first_action", {
                        "basis": "verified_execution_receipt",
                        "action": action_label or "runtime-invocation",
                    })
                fact_id = insert_fact("receipt", {})
                db.execute(
                    "UPDATE lease_history SET state='completed',ended_at=? WHERE project_id=? AND goal_ref=? AND unit_ref=? AND fence=?",
                    (ts, project_id, goal_ref, unit_ref, lease["fence"]),
                )
                db.execute(
                    "UPDATE leases SET state='returned',token_hash=NULL,updated_at=? WHERE project_id=? AND goal_ref=? AND unit_ref=? AND fence=? AND state='active'",
                    (ts, project_id, goal_ref, unit_ref, lease["fence"]),
                )
                self._event(db, member_id, "execution_completed", "runtime:" + runtime_id,
                            source_ref, ts, {"fence": lease["fence"], "outcome": outcome})
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return self.get_fact(fact_id)

    def record_execution_result(self, assignment_id: str, *, project_id: str,
                                goal_ref: str, unit_ref: str, fence: int,
                                source_ref: str, receipt_bytes: bytes,
                                evidence: Iterable[dict],
                                outcome: str, occurred_at: float | None = None,
                                now: float | None = None) -> dict:
        """Record a receipt against its original lease, even after control moved on.

        The member/runtime/model are read from immutable lease history, never from
        the late caller. A stale result appends attribution only; it cannot update
        the current lease or assignment.
        """
        assignment_id = _identifier(assignment_id, "assignment id")
        project_id = _identifier(project_id, "project id")
        goal_ref = _identifier(goal_ref, "goal ref")
        unit_ref = _identifier(unit_ref, "unit ref")
        source_ref = _reference(source_ref, "source ref")
        refs = _refs(evidence)
        prefix = f"stage-e://{goal_ref}/runtime/receipts/"
        invocation = source_ref[len(prefix):] if source_ref.startswith(prefix) else ""
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}", invocation):
            raise MemberError("late result must reference a Stage E receipt in this goal")
        if not isinstance(receipt_bytes, bytes):
            raise MemberError("verified receipt bytes are required")
        try:
            receipt = json.loads(receipt_bytes)
        except (ValueError, UnicodeDecodeError):
            raise MemberError("late result receipt is invalid") from None
        if (not isinstance(receipt, dict) or receipt.get("invocationId") != invocation
                or receipt.get("status") != outcome):
            raise MemberError("late result does not match its receipt payload")
        receipt_hash = hashlib.sha256(receipt_bytes).hexdigest()
        if len(refs) != 1 or refs[0]["kind"] != "task_receipt" or refs[0]["ref"] != source_ref or refs[0]["sha256"] != receipt_hash:
            raise MemberError("late result evidence does not match receipt bytes")
        if type(fence) is not int or fence < 1:
            raise MemberError("valid fence required")
        if outcome not in {"succeeded", "failed", "unknown", "cancelled"}:
            raise MemberError("invalid execution outcome")
        ts = _now() if now is None else float(now)
        occurred = _now() if occurred_at is None else float(occurred_at)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT * FROM responsibility_facts WHERE source_system='stage-e' AND source_ref=? AND event_type='receipt'",
                (source_ref,),
            ).fetchone()
            if existing:
                prior = self._fact(existing)
                if (prior["assignment_id"] != assignment_id or prior["project_id"] != project_id
                        or prior["goal_ref"] != goal_ref or prior["unit_ref"] != unit_ref
                        or prior["fence"] != fence or prior["evidence"] != refs
                        or prior["outcome"] != outcome
                        or (occurred_at is not None and prior["occurred_at"] != occurred)):
                    raise MemberError("execution receipt key was reused for a different result")
                db.commit()
                return prior
            history = db.execute("SELECT * FROM lease_history WHERE project_id=? AND goal_ref=? AND unit_ref=? AND fence=?",
                                 (project_id, goal_ref, unit_ref, fence)).fetchone()
            if not history:
                raise LeaseConflict("receipt has no original lease")
            if history["assignment_id"] != assignment_id:
                raise NotEligible("receipt fence belongs to a different assignment")
            current = db.execute("SELECT fence,state,expires_at FROM leases WHERE project_id=? AND goal_ref=? AND unit_ref=?",
                                 (project_id, goal_ref, unit_ref)).fetchone()
            late = (not current or current["fence"] != fence or current["state"] != "active"
                    or current["expires_at"] <= ts or history["state"] != "active")
            assignment = db.execute("SELECT status FROM assignments WHERE assignment_id=?", (history["assignment_id"],)).fetchone()
            if not assignment:
                raise MemberError("original assignment missing")
            # A known prior assignment may already be handed off; the result is still attributable.
            fact_id = "fact_" + uuid.uuid4().hex
            db.execute("INSERT INTO responsibility_facts(fact_id,assignment_id,member_id,project_id,goal_ref,unit_ref,runtime_id,model_id,event_type,source_system,source_ref,evidence_json,outcome,occurred_at,recorded_at,fence,late,detail_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (fact_id, history["assignment_id"], history["member_id"], project_id, goal_ref,
                        unit_ref, history["runtime_id"], history["model_id"], "receipt",
                        "stage-e", source_ref, _json(refs), outcome, occurred, ts, fence,
                        1 if late else 0, _json({"lease_state_at_result": history["state"]})))
            if not late:
                db.execute("UPDATE lease_history SET state='completed',ended_at=? WHERE project_id=? AND goal_ref=? AND unit_ref=? AND fence=?",
                           (ts, project_id, goal_ref, unit_ref, fence))
                db.execute("UPDATE leases SET state='returned',token_hash=NULL,updated_at=? WHERE project_id=? AND goal_ref=? AND unit_ref=? AND fence=? AND state='active'",
                           (ts, project_id, goal_ref, unit_ref, fence))
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return self.get_fact(fact_id)

    def current_controller(self, project_id: str, goal_ref: str, unit_ref: str,
                           *, now: float | None = None) -> dict | None:
        project_id = _identifier(project_id, "project id")
        goal_ref = _identifier(goal_ref, "goal ref")
        unit_ref = _identifier(unit_ref, "unit ref")
        ts = _now() if now is None else float(now)
        db = self._connect()
        try:
            row = db.execute("SELECT * FROM leases WHERE project_id=? AND goal_ref=? AND unit_ref=? AND state='active' AND expires_at>?",
                             (project_id, goal_ref, unit_ref, ts)).fetchone()
            if not row:
                return None
            return {"member_id": row["member_id"], "assignment_id": row["assignment_id"],
                    "runtime_id": row["runtime_id"], "model_id": row["model_id"],
                    "fence": row["fence"], "expires_at": row["expires_at"]}
        finally:
            db.close()

    def record_review(self, reviewer_assignment_id: str, *, project_id: str, goal_ref: str,
                      unit_ref: str | None, candidate_ref: str, candidate_sha256: str,
                      verdict: str, source_system: str = "independent-review",
                      source_ref: str, evidence: Iterable[dict], occurred_at: float | None = None) -> dict:
        """Persist reviewer identity and artifact relation for later conflict checks."""
        if source_system != "independent-review":
            raise MemberError("review facts must use the independent-review source")
        if verdict not in {"accepted", "rejected", "conditional", "unknown"}:
            raise MemberError("invalid review verdict")
        if not _SHA256.fullmatch(candidate_sha256 or ""):
            raise MemberError("review target requires SHA-256")
        refs = _refs(evidence)
        db = self._connect()
        try:
            row = self._check_task_assignment(db, reviewer_assignment_id, project_id,
                                              goal_ref, unit_ref, require_active=True)
            if "review" not in _json_read(row["scope_json"], []):
                raise NotEligible("review assignment scope is required")
            reviewer = row["member_id"]
        finally:
            db.close()
        return self.record_task_fact(
            reviewer_assignment_id, project_id=project_id, goal_ref=goal_ref, unit_ref=unit_ref,
            event_type="review", source_system=source_system, source_ref=source_ref,
            evidence=refs, outcome=verdict, occurred_at=occurred_at,
            details={"candidate_ref": _reference(candidate_ref, "candidate ref"),
                     "candidate_sha256": candidate_sha256, "reviewer_member_id": reviewer},
        )

    def review_relationships(self, project_id: str, goal_ref: str, *, candidate_ref: str | None = None) -> dict:
        """Return project-scoped author/reviewer links for independent audit modules."""
        project_id = _identifier(project_id, "project id")
        goal_ref = _identifier(goal_ref, "goal ref")
        if candidate_ref:
            candidate_ref = _reference(candidate_ref, "candidate ref")
        db = self._connect()
        try:
            rows = db.execute("SELECT * FROM responsibility_facts WHERE project_id=? AND goal_ref=? AND event_type IN ('contribution','review') ORDER BY occurred_at,recorded_at",
                              (project_id, goal_ref)).fetchall()
            authors: dict[tuple[str, str], set[str]] = {}
            reviews = []
            for row in rows:
                d = _json_read(row["detail_json"], {})
                target = d.get("candidate_ref") or d.get("artifact_ref")
                if not target or (candidate_ref and target != candidate_ref):
                    continue
                key = (row["project_id"], target)
                if row["event_type"] == "contribution":
                    authors.setdefault(key, set()).add(row["member_id"])
                else:
                    reviews.append({"candidate_ref": target, "reviewer_member_id": row["member_id"],
                                    "assignment_id": row["assignment_id"], "verdict": row["outcome"],
                                    "fact_id": row["fact_id"], "source_ref": row["source_ref"]})
            links = []
            for review in reviews:
                key = (project_id, review["candidate_ref"])
                candidate_authors = sorted(authors.get(key, set()))
                links.append({**review, "author_member_ids": candidate_authors,
                              "conflicts": review["reviewer_member_id"] in candidate_authors})
            return {"project_id": project_id, "goal_ref": goal_ref, "reviews": links}
        finally:
            db.close()

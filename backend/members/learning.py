from __future__ import annotations
from .common import (
    Iterable, MemberError, NotEligible, _EXPERIENCE_OUTCOMES, _identifier, _json, _json_read, _now, _refs, hashlib, sqlite3, uuid,
)


class LearningMixin:
    def propose_experience(self, member_id: str, project_id: str, *, method: str,
                           applies_to: Iterable[str], conditions: str, counterexamples: str,
                           outcome: str, evidence: Iterable[dict], model_scope: str | None = None,
                           confidence_bps: int = 2000, correction_of: str | None = None,
                           now: float | None = None, once_per_receipt: bool = False) -> dict:
        member_id = _identifier(member_id, "member id")
        project_id = _identifier(project_id, "project id")
        if outcome not in _EXPERIENCE_OUTCOMES:
            raise MemberError("invalid experience outcome")
        if type(confidence_bps) is not int or not 0 <= confidence_bps <= 10000:
            raise MemberError("confidence must be integer basis points")
        if not isinstance(method, str) or not method.strip() or len(method) > 4000:
            raise MemberError("experience method is required")
        if not isinstance(conditions, str) or len(conditions) > 2000:
            raise MemberError("invalid applicability conditions")
        if not isinstance(counterexamples, str) or len(counterexamples) > 2000:
            raise MemberError("invalid counterexamples")
        tags = sorted({_identifier(x, "capability tag") for x in applies_to})
        if not tags:
            raise MemberError("at least one applicability tag is required")
        refs = _refs(evidence)
        if correction_of:
            correction_of = _identifier(correction_of, "experience id")
        ts = _now() if now is None else float(now)
        experience_id = "exp_" + uuid.uuid4().hex
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            member = db.execute("SELECT status,member_kind FROM members WHERE member_id=?", (member_id,)).fetchone()
            if not member or member["status"] not in {"active", "dormant", "paused"}:
                raise NotEligible("member is not eligible to propose experience")
            if member["member_kind"] == "temporary":
                raise MemberError("temporary member experience is not retained as durable capability")
            task_rows = db.execute(
                "SELECT model_id,evidence_json FROM responsibility_facts WHERE member_id=? AND project_id=?",
                (member_id, project_id),
            ).fetchall()
            evidence_models: set[str] = set()
            for ref in refs:
                matching = [row for row in task_rows if ref in _json_read(row["evidence_json"], [])]
                if not matching:
                    raise MemberError("experience evidence must reference this member's task facts")
                evidence_models.update(row["model_id"] for row in matching if row["model_id"])
            if model_scope is None:
                if len(evidence_models) == 1:
                    model_scope = next(iter(evidence_models))
                elif len(evidence_models) >= 2:
                    model_scope = "model-agnostic"
                else:
                    raise MemberError("experience evidence must identify its producing model")
            model_scope = _identifier(model_scope, "model scope")
            if model_scope == "model-agnostic":
                if len(evidence_models) < 2:
                    raise MemberError("model-agnostic experience requires evidence from at least two models")
            elif model_scope not in evidence_models:
                raise MemberError("model-specific experience must match its evidence model")
            if correction_of:
                old = db.execute("SELECT * FROM experiences WHERE experience_id=? AND member_id=? AND project_id=?",
                                 (correction_of, member_id, project_id)).fetchone()
                if not old or old["status"] in {"retracted", "corrected"}:
                    raise MemberError("correctable experience not found in this project")
            if once_per_receipt:
                prior = db.execute(
                    "SELECT * FROM experiences WHERE member_id=? AND project_id=? AND evidence_json=? AND model_scope=?",
                    (member_id, project_id, _json(refs), model_scope)).fetchone()
                if prior:
                    return self._experience(prior)
            db.execute("INSERT INTO experiences VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (experience_id, member_id, project_id, method.strip(), _json(tags), conditions,
                        counterexamples, outcome, confidence_bps, model_scope, _json(refs),
                        "candidate", ts, ts, correction_of))
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return self.get_experience(experience_id)

    def get_experience(self, experience_id: str) -> dict:
        experience_id = _identifier(experience_id, "experience id")
        db = self._connect()
        try:
            row = db.execute("SELECT * FROM experiences WHERE experience_id=?", (experience_id,)).fetchone()
            if not row:
                raise KeyError(experience_id)
            return self._experience(row)
        finally:
            db.close()

    @staticmethod
    def _experience(row: sqlite3.Row) -> dict:
        return {"experience_id": row["experience_id"], "member_id": row["member_id"],
                "project_id": row["project_id"], "method": row["method"],
                "applies_to": _json_read(row["applies_to_json"], []),
                "conditions": row["conditions"], "counterexamples": row["counterexamples"],
                "outcome": row["outcome"], "confidence_bps": row["confidence_bps"],
                "model_scope": row["model_scope"], "evidence": _json_read(row["evidence_json"], []),
                "status": row["status"], "created_at": row["created_at"],
                "updated_at": row["updated_at"], "correction_of": row["correction_of"]}

    @staticmethod
    def _experience_review_target(row: sqlite3.Row) -> dict:
        payload = {
            "experience_id": row["experience_id"], "member_id": row["member_id"],
            "project_id": row["project_id"], "method": row["method"],
            "applies_to": _json_read(row["applies_to_json"], []),
            "conditions": row["conditions"], "counterexamples": row["counterexamples"],
            "outcome": row["outcome"], "confidence_bps": row["confidence_bps"],
            "model_scope": row["model_scope"],
            "evidence": _json_read(row["evidence_json"], []),
        }
        return {
            "candidate_ref": "experience://" + row["experience_id"],
            "candidate_sha256": hashlib.sha256(_json(payload).encode("utf-8")).hexdigest(),
        }

    def experience_review_target(self, experience_id: str) -> dict:
        """Return the immutable reference and digest reviewers must approve."""
        experience_id = _identifier(experience_id, "experience id")
        db = self._connect()
        try:
            row = db.execute("SELECT * FROM experiences WHERE experience_id=?", (experience_id,)).fetchone()
            if not row:
                raise KeyError(experience_id)
            return self._experience_review_target(row)
        finally:
            db.close()

    def review_experience(self, experience_id: str, reviewer_member_id: str, *,
                          decision: str, review_fact_id: str, confidence_bps: int | None = None,
                          reason_ref: str | None = None, now: float | None = None) -> dict:
        experience_id = _identifier(experience_id, "experience id")
        reviewer_member_id = _identifier(reviewer_member_id, "reviewer member id")
        review_fact_id = _identifier(review_fact_id, "review fact id")
        if decision not in {"confirm", "reject"}:
            raise MemberError("experience review decision must confirm or reject")
        if confidence_bps is not None and (type(confidence_bps) is not int or not 0 <= confidence_bps <= 10000):
            raise MemberError("confidence must be integer basis points")
        if reason_ref:
            reason_ref = _identifier(reason_ref, "reason ref")
        ts = _now() if now is None else float(now)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            exp = db.execute("SELECT * FROM experiences WHERE experience_id=?", (experience_id,)).fetchone()
            if not exp or exp["status"] != "candidate":
                raise MemberError("only candidate experience can be reviewed")
            if exp["member_id"] == reviewer_member_id:
                raise MemberError("experience author cannot independently review it")
            reviewer = db.execute("SELECT status,member_kind FROM members WHERE member_id=?", (reviewer_member_id,)).fetchone()
            if not reviewer or reviewer["status"] != "active" or reviewer["member_kind"] != "formal":
                raise NotEligible("reviewer must be an active formal member")
            fact = db.execute("SELECT * FROM responsibility_facts WHERE fact_id=? AND project_id=? AND goal_ref IS NOT NULL",
                              (review_fact_id, exp["project_id"])).fetchone()
            if (not fact or fact["event_type"] != "review" or fact["member_id"] != reviewer_member_id
                    or fact["source_system"] != "independent-review"
                    or fact["outcome"] != "accepted"):
                raise MemberError("confirmation requires an accepted independent review fact")
            target = self._experience_review_target(exp)
            review_details = _json_read(fact["detail_json"], {})
            if (review_details.get("candidate_ref") != target["candidate_ref"]
                    or review_details.get("candidate_sha256") != target["candidate_sha256"]):
                raise MemberError("review fact does not bind this exact experience candidate")
            refs = _json_read(exp["evidence_json"], [])
            evidence_rows = db.execute(
                "SELECT goal_ref,evidence_json FROM responsibility_facts WHERE member_id=? AND project_id=?",
                (exp["member_id"], exp["project_id"]),
            ).fetchall()
            source_goals = {row["goal_ref"] for row in evidence_rows
                            if any(ref in _json_read(row["evidence_json"], []) for ref in refs)}
            if fact["goal_ref"] not in source_goals:
                raise MemberError("experience review must be in a goal supported by its evidence")
            source_refs = {(r["kind"], r["ref"], r["sha256"]) for r in refs}
            contributors = set()
            for f in db.execute("SELECT member_id,evidence_json FROM responsibility_facts WHERE project_id=?",
                                (exp["project_id"],)).fetchall():
                if any((r.get("kind"), r.get("ref"), r.get("sha256")) in source_refs
                       for r in _json_read(f["evidence_json"], [])):
                    contributors.add(f["member_id"])
            if reviewer_member_id in contributors:
                raise MemberError("task contributor cannot independently review the experience")
            status = "confirmed" if decision == "confirm" else "rejected"
            confidence = (confidence_bps if confidence_bps is not None else exp["confidence_bps"]) if decision == "confirm" else 0
            db.execute("UPDATE experiences SET status=?,confidence_bps=?,updated_at=? WHERE experience_id=?",
                       (status, confidence, ts, experience_id))
            db.execute("INSERT INTO experience_reviews VALUES(?,?,?,?,?,?,?,?)",
                       ("exprv_" + uuid.uuid4().hex, experience_id, reviewer_member_id,
                        decision, confidence, review_fact_id, reason_ref, ts))
            if exp["correction_of"]:
                old = db.execute("SELECT status FROM experiences WHERE experience_id=?", (exp["correction_of"],)).fetchone()
                if old and old["status"] not in {"retracted", "corrected"}:
                    db.execute("UPDATE experiences SET status='corrected',updated_at=? WHERE experience_id=?",
                               (ts, exp["correction_of"]))
                    db.execute("INSERT INTO experience_reviews VALUES(?,?,?,?,?,?,?,?)",
                               ("exprv_" + uuid.uuid4().hex, exp["correction_of"], reviewer_member_id,
                                "correct", confidence, review_fact_id, reason_ref, ts))
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return self.get_experience(experience_id)

    def retract_experience(self, experience_id: str, reviewer_member_id: str, *,
                           review_fact_id: str, reason_ref: str, now: float | None = None) -> dict:
        experience_id = _identifier(experience_id, "experience id")
        reviewer_member_id = _identifier(reviewer_member_id, "reviewer member id")
        review_fact_id = _identifier(review_fact_id, "review fact id")
        reason_ref = _identifier(reason_ref, "reason ref")
        ts = _now() if now is None else float(now)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            exp = db.execute("SELECT * FROM experiences WHERE experience_id=?", (experience_id,)).fetchone()
            reviewer = db.execute("SELECT status,member_kind FROM members WHERE member_id=?", (reviewer_member_id,)).fetchone()
            fact = db.execute("SELECT * FROM responsibility_facts WHERE fact_id=?", (review_fact_id,)).fetchone()
            if not exp or exp["status"] not in {"candidate", "confirmed"}:
                raise MemberError("experience is not retractable")
            if reviewer_member_id == exp["member_id"]:
                raise MemberError("experience author cannot retract it as an independent reviewer")
            if (not reviewer or reviewer["status"] != "active" or reviewer["member_kind"] != "formal"
                    or not fact or fact["project_id"] != exp["project_id"]
                    or fact["event_type"] != "review" or fact["member_id"] != reviewer_member_id
                    or fact["source_system"] != "independent-review"):
                raise MemberError("retraction requires a recorded review fact")
            target = self._experience_review_target(exp)
            review_details = _json_read(fact["detail_json"], {})
            if (review_details.get("candidate_ref") != target["candidate_ref"]
                    or review_details.get("candidate_sha256") != target["candidate_sha256"]):
                raise MemberError("review fact does not bind this exact experience candidate")
            refs = _json_read(exp["evidence_json"], [])
            evidence_rows = db.execute(
                "SELECT goal_ref,evidence_json FROM responsibility_facts WHERE member_id=? AND project_id=?",
                (exp["member_id"], exp["project_id"]),
            ).fetchall()
            source_goals = {row["goal_ref"] for row in evidence_rows
                            if any(ref in _json_read(row["evidence_json"], []) for ref in refs)}
            if fact["goal_ref"] not in source_goals:
                raise MemberError("experience review must be in a goal supported by its evidence")
            source_refs = {(r["kind"], r["ref"], r["sha256"])
                           for r in refs}
            contributor_rows = db.execute(
                "SELECT member_id,evidence_json FROM responsibility_facts WHERE project_id=?",
                (exp["project_id"],),
            ).fetchall()
            contributors = {
                row["member_id"] for row in contributor_rows
                if any((r.get("kind"), r.get("ref"), r.get("sha256")) in source_refs
                       for r in _json_read(row["evidence_json"], []))
            }
            if reviewer_member_id in contributors:
                raise MemberError("task contributor cannot independently retract the experience")
            db.execute("UPDATE experiences SET status='retracted',confidence_bps=0,updated_at=? WHERE experience_id=?", (ts, experience_id))
            db.execute("INSERT INTO experience_reviews VALUES(?,?,?,?,?,?,?,?)",
                       ("exprv_" + uuid.uuid4().hex, experience_id, reviewer_member_id,
                        "retract", 0, review_fact_id, reason_ref, ts))
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return self.get_experience(experience_id)

    def list_experiences(self, member_id: str, project_id: str, *,
                         include_candidates: bool = False, model_id: str | None = None) -> list[dict]:
        """Project-local, verified knowledge only by default; no cross-project carry-over."""
        member_id = _identifier(member_id, "member id")
        project_id = _identifier(project_id, "project id")
        if model_id:
            model_id = _identifier(model_id, "model id")
        db = self._connect()
        try:
            statuses = ("confirmed", "candidate") if include_candidates else ("confirmed",)
            rows = db.execute("SELECT * FROM experiences WHERE member_id=? AND project_id=? AND status IN (" + ",".join("?" for _ in statuses) + ") ORDER BY created_at,experience_id",
                              (member_id, project_id, *statuses)).fetchall()
            result = [self._experience(r) for r in rows]
            return [x for x in result if not model_id or x["model_scope"] in ("model-agnostic", model_id)]
        finally:
            db.close()

    def capability_query(self, project_id: str, capability: str, *, model_id: str | None = None) -> list[dict]:
        project_id = _identifier(project_id, "project id")
        capability = _identifier(capability, "capability")
        if model_id:
            model_id = _identifier(model_id, "model id")
        db = self._connect()
        try:
            rows = db.execute("SELECT e.*,m.status AS member_status FROM experiences e JOIN members m ON m.member_id=e.member_id WHERE e.project_id=? AND e.status='confirmed' AND m.status IN ('active','dormant','paused') ORDER BY e.confidence_bps DESC,e.created_at",
                              (project_id,)).fetchall()
            result = []
            for row in rows:
                exp = self._experience(row)
                scope_matches = (exp["model_scope"] == "model-agnostic" if model_id is None
                                 else exp["model_scope"] in ("model-agnostic", model_id))
                if capability in exp["applies_to"] and scope_matches:
                    result.append({**exp, "member_status": row["member_status"]})
            return result
        finally:
            db.close()

    def correct_experience(self, experience_id: str, *, method: str, applies_to: Iterable[str],
                           conditions: str, counterexamples: str, outcome: str,
                           evidence: Iterable[dict], model_scope: str | None = None,
                           confidence_bps: int = 1000, now: float | None = None) -> dict:
        old = self.get_experience(experience_id)
        if old["status"] not in {"candidate", "confirmed"}:
            raise MemberError("experience cannot be corrected")
        return self.propose_experience(old["member_id"], old["project_id"], method=method,
                                       applies_to=applies_to, conditions=conditions,
                                       counterexamples=counterexamples, outcome=outcome,
                                       evidence=evidence, model_scope=model_scope,
                                       confidence_bps=confidence_bps,
                                       correction_of=experience_id, now=now)

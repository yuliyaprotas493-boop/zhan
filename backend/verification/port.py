"""Evaluate host-authenticated immutable records against an independently reread manifest."""
import re
from batch2_protocol import Port, Refusal, digest, scope
from .core import GoalVersion, Candidate, Evidence, Review, evaluate


class Verification(Port):
    role = "D"
    required = ("resolve", "authenticate")

    def run(self, op, k, d):
        def record(kind, ref):
            value = self.deps["resolve"](ref)
            if self.deps["authenticate"](kind, ref, k.copy(), value) is not True:
                raise Refusal("UNVERIFIED_RECORD")
            return value

        contract = record("contract", d["contract_ref"])
        history = record("member_history", d["history_ref"])
        candidate = record("candidate", d["candidate_ref"])
        manifest = record("manifest", d["manifest_ref"])
        if (contract["scope"] != scope(k) or history["scope"] != scope(k)
                or history["legacy"] is not False or history["coverage"] != "registered_leases"
                or candidate["key"] != k or candidate["contract_ref"] != d["contract_ref"]
                or candidate["artifact_digest"] != d["artifact_digest"]
                or candidate["manifest_ref"] != d["manifest_ref"] or candidate["matched"] is not True
                or digest(manifest) != d["artifact_digest"]):
            raise Refusal("STALE_CANDIDATE")
        if (not contract["outputs"] or not set(contract["outputs"]) <= manifest.keys()
                or not all(re.fullmatch("[a-f0-9]{64}", v) for v in manifest.values())):
            raise Refusal("UNCOVERED_OUTPUT")
        people = history["participants"]
        if not people or not all(p["evidence_ref"] for p in people):
            raise Refusal("INCOMPLETE_HISTORY")
        workers = tuple(dict(member=p["member_id"],instance=p["runtime_id"],family=p["model_family"])
                        for p in people)
        goal = GoalVersion(k["revision"],contract["clauses"])
        cand = Candidate(d["candidate_ref"],goal.version,manifest,tuple(candidate["deleted"]),workers=workers)
        def bound(kind, ref):
            obj = record(kind,ref)
            if obj["candidate_ref"] != cand.cid or obj["contract_ref"] != d["contract_ref"]:
                raise Refusal("STALE_EVIDENCE")
            return obj
        evidence = []
        for ref in d["evidence_refs"]:
            obj = bound("tool", ref)
            if obj["kind"] not in contract["checks"][obj["clause_id"]]:
                raise Refusal("WRONG_CHECK")
            evidence.append(Evidence(obj["clause_id"],obj["kind"],ref,cand.digest,obj["passed"]))
        review = None
        if d["review_ref"]:
            r = bound("review", d["review_ref"])
            if r["history_ref"] != d["history_ref"] or r["substitute"] is not False:
                raise Refusal("UNVERIFIED_REVIEW")
            review = Review(r["reviewer"],goal.version,cand.digest,r["covered"],r["clause_hashes"],
                            r["verdict"],r["reviewed_deleted"])
        result = evaluate(goal,cand,evidence,review)
        reasons = [f["reason"].split(":")[0].upper() for f in result["failures"]]
        complete = all(contract["checks"][cid] and set(contract["checks"][cid]) <=
                       {e.kind for e in evidence if e.clause_id == cid} for cid in goal.clauses)
        if not complete:
            reasons.append("INCOMPLETE_CHECKS")
        machine = result["machine_checked"] and complete
        passed = result["independently_reviewed"]
        exempt = (contract.get("review_required") is False and not review
                  and not candidate["deleted"] and not reasons)
        if not exempt:
            reasons.extend(x.split(":")[0].upper() for x in result["pending"])
        deliverable = machine and (passed or exempt)
        acceptance = "pending"
        if d["acceptance_ref"]:
            a = bound("user_acceptance", d["acceptance_ref"])
            if not deliverable or a["decision"] not in ("accepted","rejected") or a["explicit"] is not True:
                raise Refusal("INVALID_ACCEPTANCE")
            acceptance = a["decision"]
        return dict(machine="pass" if machine else "fail",
                    review="not_required" if exempt else "pass" if passed else
                           "pending" if result["pending"] else "fail",
                    deliverable=deliverable and acceptance != "rejected",
                    acceptance=acceptance, reasons=reasons)


def build_port(*, root, deps):
    return Verification(root,deps)

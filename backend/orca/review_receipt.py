"""Read stored goal decisions without importing the web server."""
import re
import model_resources as mr


def review_receipt_view(execution):
    record = execution.get("review")
    if record is None:
        return None
    required = {"reviewer", "approved", "evidence", "outputDigest"}
    if (not isinstance(record, dict) or not required <= set(record)
            or not isinstance(record["reviewer"], str) or record["reviewer"] not in mr.org.SEATS
            or type(record["approved"]) is not bool
            or not isinstance(record["evidence"], str) or not record["evidence"].strip()
            or not isinstance(record["outputDigest"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", record["outputDigest"])
            or record["outputDigest"] != execution.get("outputDigest")):
        raise ValueError("stored review receipt does not match the current result")
    model_evidence = record.get("modelEvidence")
    if model_evidence is None:
        decision = "approve" if record["approved"] else "reject"
        conditions = []
    else:
        if not isinstance(model_evidence, dict):
            raise ValueError("stored model review evidence is invalid")
        decision = model_evidence.get("decision")
        conditions = model_evidence.get("conditions")
        if (decision not in ("approve", "conditional", "reject")
                or record["approved"] != (decision == "approve")
                or not isinstance(conditions, list)
                or not all(isinstance(item, str) for item in conditions)):
            raise ValueError("stored model review decision is invalid")
    evidence = record["evidence"].strip()
    visible_conditions = [item[:1000] for item in conditions[:20]]
    return {"reviewer": record["reviewer"], "approved": record["approved"],
            "decision": decision, "method": "model" if model_evidence is not None else "operator",
            "evidence": evidence[:4000], "evidenceTruncated": len(evidence) > 4000,
            "conditions": visible_conditions,
            "conditionsTruncated": len(conditions) > 20 or any(len(item) > 1000 for item in conditions[:20]),
            "outputDigest": record["outputDigest"]}

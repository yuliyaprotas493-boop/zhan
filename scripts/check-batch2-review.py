"""Offline policy cases for the first D submission. No real review or signing."""
from dataclasses import replace
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


def main():
    try:
        from verification import Candidate, Evidence, GoalVersion, Review, evaluate
    except ImportError:
        print('{"state":"not_connected"}')
        return 2
    goal = GoalVersion(2, {"c": {"text": "check", "constraints": []}})
    candidate = Candidate("fixture", 2, {"a": "a"*64},
                          workers=({"member": "one", "instance": "i", "family": "X"},))
    ev = Evidence("c", "test", "test-ref", candidate.digest, True)
    review = Review({"member": "two", "instance": "j", "family": "Y"},
                    2, candidate.digest, ("c",), goal.clause_hashes)
    rows = [
        ("complete_fixture", candidate, ev, review, True),
        ("pending_review", candidate, ev, None, False),
        ("missing_identity", candidate, ev, replace(review, reviewer={}), False),
        ("wrong_candidate_version", replace(candidate, goal_version=1), ev, review, False),
        ("missing_evidence_reference", candidate, replace(ev, ref=""), review, False),
    ]
    failed = 0
    for name, cand, e, r, expected in rows:
        actual = evaluate(goal, cand, [e], r)["deliverable"]
        print(json.dumps(dict(case=name, expected=expected, actual=actual)))
        failed += actual is not expected
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())

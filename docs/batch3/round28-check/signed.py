"""Offline verification of preserved, already signed v2 reports against their archived public identities."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path("backend").resolve()))
from stage_e.development_queue import _decision, _evidence, _read_decision

BASE = Path(__file__).resolve().parent.parent / "round25-audit"


def check():
    goals = json.loads((BASE / "goals.json").read_bytes())
    assert set(goals) == {"search37", "top37", "excess37"}
    for key, goal in sorted(goals.items()):
        folder = BASE / key
        raw = (folder / "request.json").read_bytes()
        request = json.loads(raw)
        assert request["protocol"] == "zhan.change.trial.v2" and request["goal"] == goal
        assert request["round"] == 1
        reviewer = json.loads((BASE / f"reviewer-{key}.json").read_bytes())
        assert reviewer == request["reviewer"] and reviewer["member"] != request["author"]
        host = SimpleNamespace(trusted_reviewer=reviewer)
        rid = sha256(raw).hexdigest()
        decision, _ = _read_decision(folder / "decision.json")
        verified = _decision(host, rid, decision)
        report = BASE / f"trial-{rid[:12]}.json"
        assert verified["decision"] == "pass" and verified["reason"] == json.loads(report.read_bytes())["reason"]
        _, issue = _evidence(host, report, raw, decision)
        assert issue is None, issue
        print(goal, "existing round 1 pass, archived public identity signature and v2 report matched")


if __name__ == "__main__":
    check()

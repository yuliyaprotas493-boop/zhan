"""Public round 22 extracts only. No service, authority, signature or acceptance."""
from hashlib import sha256
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
AUDIT = BASE / "round22-audit"


def read(path):
    return json.loads(path.read_bytes())


def check_grant():
    pair = BASE / "round22" / "paired"
    record = read(pair / "source" / "record-390.json")
    verdict = read(AUDIT / "mentor-reuse-3ac56b50f3c9.json")
    assert verdict["goal"] == record["goal"] == "g-c8155ce4f6"
    assert verdict["acceptanceSHA256"] == record["receipt"]
    assert verdict["action"] == "confirm" and verdict["term"]
    assert f'Settled proposal-1-2 decision 676 {verdict["decisionReceipt"]}' in verdict["replay"]
    assert verdict["target"]["candidate_sha256"] in verdict["replay"]
    assert verdict["controlHash"] in verdict["replay"]
    stages = (
        ("source/reuse-available-waiting", "available", "waiting", "allow"),
        ("source/reuse-enabled-enabled", "enabled", "enabled", None),
        ("stop/reuse-enabled-disabled", "enabled", "disabled", "stop"),
        ("stop/reuse-disabled-disabled", "disabled", "disabled", None),
    )
    for name, before, after, action in stages:
        row = read(pair / (name + ".json"))
        assert row["goal"] == verdict["goal"] and row["capsule"] == record["capsule"]
        assert (row["before"], row["after"]) == (before, after)
        if action:
            post, = row["posts"]
            assert post["action"] == action and post["capsuleSha256"] == row["capsule"]
            if action == "stop":
                assert post["revision"] == verdict["revision"]
        else:
            assert not row["posts"]
    print("Public extracts", record["goal"], "separate confirmation and stop, last state disabled")


def trials(log, goal, expected):
    """Tie both trial reports, reasons and previous request bodies to the archived log."""
    lines = (AUDIT / log).read_text().splitlines()
    trials = [line.split()[3:] for line in lines if line.startswith("Verified signed trial ")]
    assert [row[1] for row in trials] == expected
    results = []
    for version, (rid, decision, report_hash) in enumerate(trials, 1):
        raw = (AUDIT / f"trial-{rid[:12]}.json").read_bytes()
        assert sha256(raw).hexdigest() == report_hash
        report = json.loads(raw)
        assert report["decision"] == decision
        assert sha256(report["requestOriginal"].encode()).hexdigest() == report["requestSHA256"] == rid
        req = json.loads(report["requestOriginal"])
        assert req["goal"] == goal and req["round"] == version
        row = dict(original=req["original"], reason=report["reason"], version=version, decision=decision)
        if decision == "pass":
            download = read(BASE / "round22" / "label" / "download-390.json")
            assert download["trial"] == rid and download["rehearsal"] and not download["ownerAccepted"]
            assert download["restored"] and download["post"] == [["POST", "archive", 200]]
            assert sha256(req["patch"].encode()).hexdigest() == download["files"]["forward.patch"]
            row.update(forward=req["patch"], paths=download["changed"], trial=rid)
        row["calls"] = []
        labels = {"decision": "决策", "architecture": "架构", "engineering": "工程"}
        for line in lines:
            if line.startswith(f"Settled proposal-{version}-"):
                _, unit, role, count, receipt = line.split()
                assert unit == f"proposal-{version}-{len(row['calls']) + 1}" and len(receipt) == 64
                row["calls"].append(dict(attempt=version, name=labels[role], settled=True,
                                         tokens=int(count), status="succeeded"))
        assert len(row["calls"]) == 3
        results.append(row)
    assert results[0]["original"] == results[1]["original"]
    assert results[0]["reason"] != results[1]["reason"]
    print("Public extracts", goal, *expected, "both reports and request hashes matched")
    return results


def pairs():
    return (trials("list22-final.log", "g-f7f1a26f2f", ["revise", "revise"]),
            trials("label-completed.log", "g-af8b578604", ["revise", "pass"]))


if __name__ == "__main__":
    check_grant()
    pairs()

"""Recompute the public ZM-01 review records. No model, project state, keys or signing."""
import hashlib
import json
from pathlib import Path

base = Path(__file__).parent / "trial-ff7d44aa"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(data):
    return sha(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode())


def read(path):
    return json.loads(path.read_bytes())


def check(folder, plan, summary, decision):
    results = [read(folder / f"{i}.json") for i in range(1, plan["calls"]+1)]
    assert summary["counts"] == {key: sum(item["counts"][key] for item in results)
                                 for key in ("prompt", "completion", "total")}
    assert summary["elapsedMs"] == sum(r["elapsedMs"] for r in results)
    assert plan["checks"] == sha((base / "checks.txt").read_bytes())
    assert plan["trial"] == read(base / "inspect.json")["trial"] == summary["trial"]
    assert plan["coverage"] == summary["coverage"]
    assert [i for c in plan["coverage"] for i in range(c["first"],c["last"]+1)] == list(range(1,101))
    for req, result, review in zip(plan["requests"], results, summary["reviews"], strict=True):
        assert digest(req) == result["request"] and result["engine"] == plan["engine"]
        assert result["counts"]["completion"] + result["counts"]["prompt"] == result["counts"]["total"]
        answer, end = json.JSONDecoder().raw_decode(result["raw"].lstrip())
        assert result["raw"].lstrip()[end:].strip() in ("", "[end of text]")
        assert answer == review and answer["decision"] == decision
    report = dict(plan, requests=list(map(digest,plan["requests"])), results=results,
                  reviews=summary["reviews"], receipts=list(map(digest,results)), decision=decision,
                  counts=summary["counts"], elapsedMs=summary["elapsedMs"])
    assert digest(report) == read(folder / "complete")
    print(folder.name, digest(report), summary["counts"], decision)


first, joint = base / "judge", base / "joint"
prior = read(first / "result.json")
segmented = read(first / "plan.json")
hold = read(first / "hold.json")
assert prior["decision"] == hold["decision"] == "unknown" and hold["status"] == "insufficient"
assert hold["replayOnly"] and hold["remainingCalls"] == 0
assert all(prior[k] == hold[k] for k in prior)
check(first, segmented, prior, "无法判断")
whole = read(joint / "request.json")
prompt = whole["requests"][0]["prompt"]
message = json.loads(prompt.split("<|im_start|>user\n")[1].split("<|im_end|>")[0])
assert message["trial"] == segmented["trial"] == whole["trial"]
assert message["checks"] == (base / "checks.txt").read_text()
assert message["original"] == read(base / "inspect.json")["original"]
assert "patch " + sha(message["patch"].encode()) in (base / "rebuild.log").read_text()
assert whole["outputs"] == segmented["outputs"] == digest(read(base / "inspect.json")["outputs"])
lines = (joint / "judge.txt").read_text().splitlines()
summary = json.loads(lines[0])
assert summary["decision"] == "pass" and summary["priorUsage"] == hold["usage"]
check(joint, whole, summary, "正向")
for name in ("prompt", "completion", "total"):
    assert summary["usage"][name] == prior["counts"][name] + summary["counts"][name]
assert summary["usage"]["elapsedMs"] == prior["elapsedMs"] + summary["elapsedMs"]
assert summary["usage"]["calls"] == prior["calls"] + summary["calls"] == 5
assert prior["paidLimit"] == summary["paidLimit"] == 0
assert [int(t.split()[1]) for t in lines[1:4]] == [3,1,3]
assert json.loads("\n".join(lines[4:])) == dict(trial=whole["trial"], receiptsSigned=7, ownerAccepted=False)
print(summary["usage"], "7 receipts, ownerAccepted=false")

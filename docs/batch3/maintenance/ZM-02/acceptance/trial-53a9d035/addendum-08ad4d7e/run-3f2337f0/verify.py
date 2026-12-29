"""Read-only public receipt and usage checks. Does not load a model or private project."""
from hashlib import sha256
import json
from pathlib import Path

here = Path(__file__).resolve().parent
frozen = here.parent
trial = frozen.parent


def raw_hash(raw):
    return sha256(raw).hexdigest()


def digest(document):
    return raw_hash(json.dumps(document, ensure_ascii=False, sort_keys=True,
                               separators=(",", ":")).encode())


def read(path):
    return json.loads(path.read_bytes())


def check():
    if not __debug__:
        raise RuntimeError("Assertions required")
    plan = read(here / "plan-digests.json")
    budget = read(frozen / "plan.json")
    result = read(here / "1.json")
    assert digest(result) == raw_hash((here / "1.json").read_bytes())
    assert digest(result) == "abc6529abcc10bfdf398fe898a91c3ba2d2e638ade072c70188f59ba2c48858f"
    assert plan["checks"] == raw_hash((trial / "checks.txt").read_bytes())
    assert plan["outputs"] == digest(read(trial / "inspect.json")["outputs"])
    assert plan["requests"] == [result["request"]] and plan["engine"] == result["engine"]
    assert plan["calls"] == 1 and plan["paidLimit"] == 0
    assert plan["trial"] == read(trial / "inspect.json")["trial"]
    assert all(plan[k] == budget[k] for k in (
        "calls", "paidLimit", "trial", "engine", "protocol", "coverage", "maxTotal", "maxOutput"))
    stdout = (here / "result.txt").read_text().splitlines()
    summary = json.loads(stdout[0])
    assert all(summary[k] == v for k, v in budget.items())
    raw = result["raw"].lstrip()
    review, end = json.JSONDecoder().raw_decode(raw)
    assert raw[end:].strip() == "[end of text]"
    assert set(review) == {"basis", "counterexample", "decision"}
    assert summary["reviews"] == [review] and review["decision"] == "正向"
    assert len(review["basis"]) == 100 and len(review["counterexample"]) == 46
    assert summary["decision"] == "pass" and summary["remainingCalls"] == 0
    assert summary["request"] == plan["trial"]
    counts = result["counts"]
    assert counts["prompt"] + counts["completion"] == counts["total"] <= plan["maxTotal"]
    assert counts["completion"] <= plan["maxOutput"] and counts == summary["counts"]
    assert summary["elapsedMs"] == result["elapsedMs"]
    report = dict(plan, results=[result], receipts=[digest(result)], reviews=[review],
                  decision=review["decision"], counts=counts, elapsedMs=result["elapsedMs"])
    assert digest(report) == read(here / "complete")
    previous = read(trial / "account-4624c179/account.json")
    first = read(trial / "judge/1.json")
    assert previous["receipt"] == digest(first) and previous["decision"] == "unknown"
    assert previous["usage"] == summary["priorUsage"]
    combined = summary["usage"]
    for k in ("prompt", "completion", "total"):
        assert combined[k] == counts[k] + previous["usage"][k] == counts[k] + first["counts"][k]
    assert combined["elapsedMs"] == first["elapsedMs"] + result["elapsedMs"]
    assert combined["calls"] == previous["usage"]["calls"] + plan["calls"] == 2
    assert stdout[1] == "独审已核对并签署本批 1 份实际回执。"
    delivery = json.loads("\n".join(stdout[2:]))
    assert delivery == dict(trial=plan["trial"], receiptsSigned=1, ownerAccepted=False)
    print("report", digest(report), summary["decision"])
    print("new", counts, result["elapsedMs"], "ms")
    print("total", combined)
    print("receiptsSigned", delivery["receiptsSigned"], "ownerAccepted", delivery["ownerAccepted"])


if __name__ == "__main__":
    check()

"""Recompute the public ZM-02 report without accessing any private project or engine."""
from hashlib import sha256
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent / "trial-53a9d035"
JUDGE = BASE / "judge"


def read(path):
    return json.loads(path.read_bytes())


def sha(raw):
    return sha256(raw).hexdigest()


def digest(obj):
    return sha(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode())


def compare():
    assert __debug__
    meta = read(BASE / "inspect.json")
    budget = read(BASE / "plan.json")
    plan = read(JUDGE / "plan.json")
    result = read(JUDGE / "1.json")
    assert all(plan[k] == v for k, v in budget.items())
    assert plan["authorFamily"] == "gpt" and plan["reviewerFamily"] == "qwen3-4b"
    assert plan["trial"] == meta["trial"] and plan["outputs"] == digest(meta["outputs"])
    assert plan["checks"] == sha((BASE / "checks.txt").read_bytes())
    assert plan["coverage"] == [dict(first=1, last=5, files=["src/stage-e-genui/v9/SpaceViews.tsx"])]
    assert plan["calls"] == 1 and plan["paidLimit"] == 0
    request, = plan["requests"]
    assert digest(request) == result["request"] and result["engine"] == plan["engine"]
    message = json.loads(request["prompt"].split("<|im_start|>user\n")[1].split("<|im_end|>")[0])
    assert message["checks"] == (BASE / "checks.txt").read_text()
    assert "320、390触控一次或1280键盘Enter一次都清空旧筛选，显示两条" in message["checks"]
    for width in (320, 390, 1280):
        observed = read(BASE / "extra" / f"{width}.json")
        assert observed["filter"] == "木版画" and observed["unfiltered"] is True
        assert observed["interaction"] == ("keyboard" if width == 1280 else "touch")
    assert message["original"] == meta["original"] and message["trial"] == meta["trial"]
    assert sha(message["patch"].encode()) == "f8ad772bc985682a35e1dd09e5dcd66d462e64d230dd2ba93424eb64405654b3"
    counts = result["counts"]
    assert counts["prompt"] + counts["completion"] == counts["total"] <= plan["maxTotal"] == 4096
    assert counts["completion"] <= plan["maxOutput"] == 256
    review, end = json.JSONDecoder().raw_decode(result["raw"].lstrip())
    assert result["raw"].lstrip()[end:].strip() in ("", "[end of text]")
    # No report was sealed. Do not manufacture one from the raw response.
    assert set(review) == {"basis", "counterexample", "decision"}
    assert review["decision"] == "无法判断"
    assert len(review["basis"]) == 106 and len(review["counterexample"]) == 39
    assert not (JUDGE / "complete").exists()
    assert digest(result) == sha((JUDGE / "1.json").read_bytes())
    assert digest(result) == "5b63b72753485eda4c98d081c0ce24985d87fe149c1ebc3bcc5696d3c95b0080"
    assert (JUDGE / "progress.txt").read_text().strip() == "操作未完成。缺少明确审阅结果、依据或反例"
    print("request", digest(request))
    print("result", digest(result))
    print("recorded", counts, result["elapsedMs"], "ms")
    print("raw decision", review["decision"], "basis", len(review["basis"]), "limit", 100)
    print("Unsealed result. No report or approval.")


if __name__ == "__main__":
    compare()

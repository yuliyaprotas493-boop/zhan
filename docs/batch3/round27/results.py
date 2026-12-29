"""Recompute observed coverage, timing and partial-order checks from published runs."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
UX = BASE.parent/"round27-usage"


def read(p):
    return json.loads(p.read_bytes())


def digests(index):
    results = {}
    for line in index.read_text().splitlines():
        digest, file = line.split("  ", 1)
        assert file not in results and sha256((index.parent/file).read_bytes()).hexdigest() == digest
        results[file] = digest
    return results


def check():
    if not __debug__:
        raise SystemExit("Enable assertions")
    names = ["直接办理", "只查重，不删除", "仅讨论"]
    prev = read(UX/"followup/observed.json")
    curr = read(UX/"result28/observed.json")
    digests(UX/"result28/SHA256SUMS")
    assert prev["revision"].startswith("871289e") and curr["revision"].startswith("a9728f3")
    assert len(prev["rows"])==24 and len(curr["rows"])==30
    def prompts(rows):
        return [(r["case"],r["text"],r["width"]) for r in rows]
    assert prompts(prev["rows"]) == prompts(curr["rows"][:24])
    for group, counts in [(prev["rows"],(5,5,14)),(curr["rows"][:24],(8,7,9)),(curr["rows"][24:],(0,0,6))]:
        assert Counter(r["initial"] for r in group) == Counter(dict(zip(names,counts)))
        for r in group:
            assert r["samplesUnchanged"] and not r["blocked"] and not r["errors"]
            if r["initial"]=="仅讨论":
                assert r["goals"]==r["receipts"]==0
            if r["initial"]=="直接办理":
                assert r["goals"]==1 and r["receipts"]==3 and r["goalStatus"]=="awaiting_review"
    resume = read(UX/"result28/resume.json")
    assert resume["sha256"] == curr["sha256"] and resume["sameGoal"] and resume["linked"] and resume["existing"]
    assert resume["goalsBeforeStart"] == resume["receiptsBeforeStart"] == 0 and not resume["reoffer"]
    assert not resume["errors"] and resume["goals"] == 1 and resume["receipts"] == 3
    assert resume["posts"].count("goals")==1 and "orders" not in resume["posts"] and "0 条" not in resume["backdrop"]
    shots = digests(BASE/"screens.sha256")
    assert len(shots)==12
    goals = set()
    for width in (320,390,1366):
        for case in ("double","lost","short"):
            row = read(BASE/f"partial/{case}{width}/result.json")
            assert row["width"] == width and row["case"]==case and row["archiveSha256"]==prev["sha256"]
            assert row["posts"] == ["intent-preview","deliberations","orders"]
            assert row["droppedReplies"] == int(case=="lost") and row["status"]=="awaiting_review"
            assert not (row["errors"] or row["dialogs"] or row["externalRequests"] or row["modelCalls"])
            assert row["objective"]=="查找内容相同的文件" and row["ownerAcceptance"] is False
            assert row["receipts"] == len(row["unchangedReceipts"]) == 3
            goals.add(row["goal"])
    assert len(goals)==9
    times = {}
    for tag in ("5f76ae4","47b8b29"):
        rows = [json.loads(s) for s in (BASE/f"regression/benchA-{tag}.jsonl").read_text().splitlines()]
        assert [r["files"] for r in rows]==[3,99]
        for r in rows:
            assert r["revision"].startswith(tag) and r["files"]==r["receipts"]==r["settled"]
            assert r["replayedOnce"] and r["status"]=="awaiting_review"
            assert r["accepted"] is False and r["modelCalls"]==0
        times[tag]=rows[1]
    a,b=times.values()
    assert a["stations"]==b["stations"]==4 and a["checkedAtReply"]==99 and b["checkedAtReply"]==0
    return dict(coverage=len(goals), replyDecrease=round((1-b["replyMs"]/a["replyMs"])*100,1),
                waitIncrease=round((b["toPendingMs"]/a["toPendingMs"]-1)*100,1))


if __name__=="__main__":
    print(check())

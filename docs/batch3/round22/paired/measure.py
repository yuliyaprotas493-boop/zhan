"""Read only the frozen rehearsal. No signing, disclosure of prompts, or model calls."""
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from zipfile import ZipFile

from batch2_protocol import digest
from stage_e.proposal_trace import responsible
from stage_e.change_proof import verify

HERE = Path(__file__).resolve().parent
LOGS = HERE.parents[1]/"round22-audit"
WISH = (HERE/"wish.txt").read_text()
assert sha256(WISH.encode()).hexdigest() == "192b5147193f159b69751a882c672d0a1b816d942c9e4b11fb4baf3e333e916c"


def sha(data):
    return sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def collect(root,name,gid,log,proof):
    work = root/name/"work"
    goal = work/"goals"/gid
    assert read(work/"authority.json")["rehearsal"] is True
    def record(kind,ref):
        raw = (work/"records"/ref).read_bytes()
        assert sha(raw)==ref
        tag,data = json.loads(raw)
        assert kind==tag and digest([tag,data])==ref
        return data
    mandate = record("mandate",read(goal/"mandate.json"))
    proposal = record("proposal",read(goal/"proposal-1.json"))
    verdict = read(goal/"verification-report.json")
    assert mandate["goal"]==gid and mandate["authorVersion"]==18 and proposal["mandate"]==digest(mandate)
    assert not list(goal.glob("proposal-2*")) and not (goal/"acceptance.json").exists()
    assert verdict["verdict"]=="PASS" and verdict["integrity_passed"] and verdict["task_passed"]
    meta = read(goal/"meta.json")
    assert meta["status"]=="completed" and verdict["verifiedCapsule"]==meta["capsule"]["integrity"]
    report = (LOGS/log).read_text()
    trial = read(goal/"trial-1.json")
    assert f"Verified signed trial {trial} pass" in report
    reviewer = root/("mentor-reviewer.json" if name=="mentor" else "reviewer.json")
    with ZipFile(root/name/proof) as file:
        data = {k:file.read(k) for k in file.namelist()}
    checked = verify(data,read(reviewer))
    req = json.loads(data["trial.json"])
    assert sha(data["trial.json"])==trial and req["original"]==mandate["body"]["text"]
    assert req["goal"]==gid and req["round"]==1 and req["reviewer"]==read(reviewer)
    assert len(req["sources"])==32 and checked["reviewSignatures"]==1
    finished, = [event["at"] for event in map(json.loads,(goal/"events.jsonl").read_bytes().splitlines())
                 if event["kind"]=="goal_completed" and event["goalId"]==gid]
    calls = []
    for folder in sorted(goal.glob("proposal-*-*")):
        bound = read(folder/"bound.json")
        settled = read(folder/"settled.json")
        key = bound["key"]
        iid = key["invocation_id"]
        receipt, = work.glob("private/units/*/runtime/receipts/"+iid+".json")
        raw = receipt.read_bytes()
        r = json.loads(raw)
        request = json.loads(record("context",bound["context"])["text"])
        role = responsible(request)
        counts = r["counts"]
        assert digest(request)==r["request"]
        assert r["invocationId"]==iid and r["goalId"]==gid and r["status"]==settled["state"]=="succeeded"
        assert key["unit_id"]==folder.name and key["goal_id"]==gid
        assert counts["prompt"]+counts["completion"]==counts["total"]>0 and r["elapsedMs"]>0
        assert f'Settled {folder.name} {role} {counts["total"]} {sha(raw)}' in report
        calls.append(dict(unit=folder.name,role=role,request=r["request"],response=sha(r["raw"].encode()),
                          receipt=sha(raw),ms=r["elapsedMs"],**counts))
    db = sqlite3.connect((work/"goals/.requests.sqlite3").as_uri()+"?mode=ro",uri=True)
    try:
        usage = db.execute("SELECT mandate,record FROM development_uses WHERE goal=?",(gid,)).fetchall()
    finally:
        db.close()
    used = proposal["result"].get("comparison")
    if used:
        assert usage==[(digest(mandate),used)]
        rec = record("used-comparison",used)
        assert rec["revision"] in mandate["comparisons"] and used in report
    else:
        assert not usage and "comparisons" not in mandate
    return dict(goal=gid,original=mandate["body"]["text"],version=mandate["authorVersion"],trial=trial,
                inputs=digest(req["sources"]),patch=sha(req["patch"].encode()),outputs=req["outputs"],
                used=used,calls=calls,tokens=sum(c["total"] for c in calls),processMs=sum(c["ms"] for c in calls),
                elapsedSecondsApprox=finished-mandate["at"]//1000,proofSHA256=sha((root/name/proof).read_bytes()))


def measure(root):
    a = collect(root,"untrained","g-33c5729877","untrained-completed.log","paired.zip")
    b = collect(root,"mentor","g-170d279036","mentor-paired-completed.log","paired.zip")
    c = collect(root,"mentor","g-b515234bf9","mentor-after-stop.log","after-stop.zip")
    assert a["original"]==b["original"]==WISH and c["original"]!=WISH
    assert not a["used"] and b["used"] and not c["used"]
    for key in ("inputs","patch","outputs"):
        assert a[key]==b[key]==c[key]
    def roles(item):
        return [row["role"] for row in item["calls"]]
    assert roles(a)==roles(c)==["decision","decision","architecture","engineering"]
    assert roles(b)==["decision","architecture","engineering"]
    for i,j in enumerate((0,2,3)):
        for key in ("request","response","total"):
            assert a["calls"][j][key]==b["calls"][i][key]
    return dict(control=a,permitted=b,afterStop=c,tokensSaved=a["tokens"]-b["tokens"],
                tokensSavedPct=round(100*(1-b["tokens"]/a["tokens"]),1))


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Use normal mode with assertions enabled.")
    print(json.dumps(measure(Path(sys.argv[1])),ensure_ascii=False,indent=2))

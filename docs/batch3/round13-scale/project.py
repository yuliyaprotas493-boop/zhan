"""One short-lived host per synthetic project. No signatures or acceptance."""
import json
import os
from pathlib import Path
import resource
import sqlite3
import sys
import time
from hashlib import sha256


def cpu_us():
    out = []
    for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN):
        r = resource.getrusage(who)
        out.extend((round(r.ru_utime * 1e6), round(r.ru_stime * 1e6)))
    return out


def extract(host, view, source, start):
    goal = view["id"]
    m = host.workbench.meta(goal)
    g = m["delegation"]
    files = sorted(source.iterdir())
    ids = {f"file-{i+1}" for i in range(len(files))}
    units = [u["id"] for u in m["proposal"]["units"]]
    assert set(units) == ids | {"index"} and len(units) == len(ids) + 1
    assert set(g["pending"]) == set(m["receipts"]) == ids
    assert view["status"] == m["status"] == "awaiting_review"
    assert m["attempts"] == dict.fromkeys(ids, 1) and not m["deliverable"]
    assert not (host.workbench.gdir(goal) / "acceptance.json").exists()
    assert not m["modelCalls"] and len(g["history"]) == len(files)
    folder = host.root / "review-requests"
    assert not list(folder.glob("*.sig"))
    checks = {}
    for request in folder.glob("*.json"):
        raw = request.read_bytes()
        assert sha256(raw).hexdigest() == request.stem
        q = json.loads(raw)
        assert q["public_key"] == host.trusted_reviewer["public_key"]
        c = q["check"]
        checks[c["key"]["invocation_id"]] = c
    actual = {p.stem: p for p in host.root.glob("units/*/runtime/receipts/*.json")}
    assert len(actual) == len(files) == len(checks)
    with sqlite3.connect((host.root / "budget-ledger.sqlite3").as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        ledger = dict(db.execute("SELECT * FROM totals").fetchone())
        leases = list(db.execute("""SELECT invocation FROM leases WHERE status='settled'
            AND dispatch_state='settled' AND conflict IS NULL AND pending=0 AND reserved=0
            AND charged=0 AND goal_id=?""", (goal,)))
        assert len(leases) == len(files)
        assert {r["invocation"] for r in leases} == set(actual) == set(checks)
    assert ledger.pop("id") == 1 and ledger["settled"] == len(files)
    assert not any(v for k,v in ledger.items() if k != "settled")
    rows = []
    for entry in g["history"]:
        iid = entry["invocation_id"]
        seq = int(entry["unit_id"].split("-")[1])
        assert entry["phase"] == "awaiting_review" and entry["settled"]
        raw = actual[iid].read_bytes()
        r = json.loads(raw)
        c = checks[iid]
        assert c["key"]["unit_id"] == entry["unit_id"] and c["key"]["goal_id"] == goal
        assert c["receipt_sha256"] == sha256(raw).hexdigest()
        assert r["status"] == "succeeded" and r["invocationId"] == iid and r["capabilityId"] == "fn.sha256"
        assert r["output"] == sha256(files[seq-1].read_bytes()).hexdigest() == c["inputs"][0]["sha256"]
        a,b = entry["runtimeIntervalNs"]
        rows.append([seq, entry["station"], entry["member_id"], iid, a-start, b-start,
                     round(r["processDurationMs"] * 1000), r["output"], c["receipt_sha256"]])
    return dict(goal=goal, status=m["status"], planned=len(units), indexStation=g["stations"]["index"],
                pending=len(g["pending"]), requests=len(checks), signatures=0, accepted=0,
                deliveries=int(bool(m["deliverable"])), modelCalls=len(m["modelCalls"]),
                ledger=ledger, rows=sorted(rows))


def main(repo, source):
    sys.path.insert(0, str(repo / "backend"))
    from stage_e.local_project import open_project

    key = (repo / "docs/batch3/round6/evidence/review/reviewer6.json").read_bytes()
    assert sha256(key).hexdigest() == "ee37704ae34872ee50c86c2b8715c0714c11b03892a7319173c7b43ef69c9a7a"
    text = "生成项目文件校验清单"
    cpu = cpu_us()
    start = time.monotonic_ns()
    host = open_project(Path.cwd() / "work", source, text)
    try:
        host.trusted_reviewer = json.loads(key)
        host.rehearsal = True
        submit = time.monotonic_ns()
        view = host.submit_text(text, request_id="local-scale")
        end = time.monotonic_ns()
        usage = [b-a for a,b in zip(cpu, cpu_us())]
        max_rss = [resource.getrusage(who).ru_maxrss
                   for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)]
        data = extract(host, view, source, start)
        data.update(beginNs=start, submitNs=submit-start, endNs=end-start, cpuUs=usage, maxRssKiB=max_rss)
        Path("result.json").write_text(json.dumps(data))
    finally:
        host.close()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions are required")
    main(Path(sys.argv[1]), Path.cwd() / "input")

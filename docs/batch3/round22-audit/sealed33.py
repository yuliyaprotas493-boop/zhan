"""Offline replay of first attempts 15–17. No authority to dispatch or sign."""
import sys
import traceback
from pathlib import Path

import proposal_audit as pa
from delivery_audit import authorize, history
from stage_e.local_author import propose
from stage_e.offline_inference import decode, request


def inspect(n, work, goal):
    assert n in ("15", "16", "17") and work.parent.name == "blind" + n
    here = pa.HERE
    case = here / ("blind" + n)
    frozen = here.parent / "round22/frozen/field15-17-precommit.log"
    expected = {Path(p).parts[-2:]: h for h, p in
                (line.split() for line in frozen.read_text().splitlines())}
    for name in ("wish.txt", "SHA256SUMS"):
        assert pa.sha(pa.raw(case / name)) == expected["field" + n, name]
    for line in pa.raw(case / "SHA256SUMS").decode().splitlines():
        h, p = line.split()
        assert pa.sha(pa.raw(case / p)) == h
    for line in pa.raw(case / "SUBMIT_SHA256SUMS").decode().splitlines():
        h, p = line.split()
        assert pa.sha(pa.raw(case / p)) == h
    log = pa.raw(case / "submit.log").decode().splitlines()
    for prefix, expected_line in (("POST ", "POST /api/stage-e/goals 原话 True"),
                                  ("HTTP ", "HTTP 200 /api/stage-e/goals"),
                                  ("goalId ", "goalId " + goal),
                                  ("含原话 POST 数 ", "含原话 POST 数 1")):
        assert [line for line in log if line.startswith(prefix)] == [expected_line]
    pub = here / ("reviewer-blind" + n + ".json")
    mandate = work / "goals" / goal / "mandate.json"
    assert list((work / "goals").glob("g-*/mandate.json")) == [mandate]
    # Select the 36-file Git baseline in this CLI only. Restore the legacy
    # audit default before any subsequent checks.
    legacy = pa.BASE
    try:
        pa.BASE = pa.BLIND8_BASE
        r = pa.Review(mandate, pub)
    finally:
        pa.BASE = legacy
    assert r.revision == pa.BLIND8_BASE and len(r.files) == 36
    assert r.body["text"].encode() == pa.raw(case / "wish.txt")
    assert r.mandate["authorVersion"] == 33
    assert pa.read(r.folder / "requested-1.json")["mandate"] == pa.digest(r.mandate)
    assert {str(p.relative_to(r.project)) for p in r.project.rglob("*") if p.is_file()} == set(r.files)
    authorize(r, historical=True)
    print("Authorized", r.gid, "source", r.source, "wish", pa.sha(pa.raw(case / "wish.txt")),
          "mandate", pa.digest(r.mandate), "seats", len(r.mandate["team"]))
    print("Verified", len(r.files), "files", r.revision)
    return r


def replay_stop(r):
    def replay(system, user, schema, limit):
        unit = "proposal-1-" + str(len(r.calls) + 1)
        req = request(system, user, schema, limit, engine=r.policy["engine"])
        answer = decode(r.proposal_call(unit, req))
        print(unit, pa.digest(req))
        for line in user.splitlines():
            if "|" not in line:
                print(line)
            elif line.startswith("L"):
                label, src = line.split("|", 1)
                matches = [(p, i) for p, b in r.files.items()
                           for i, v in enumerate(b.decode().splitlines(), 1) if v == src]
                print(label, repr(src), matches[:4], len(matches))
        print(unit, answer)
        return answer

    assert pa.read(r.folder / "development-stop.json") == {"reason": "proposal"}
    try:
        propose(r.body["text"], {k: v.decode() for k, v in r.files.items()}, replay,
                version=33, feedback="")
    except ValueError as exc:
        trace = traceback.extract_tb(exc.__traceback__)
        assert all(t.name != "replay" for t in trace)
        print("Stopped", type(exc).__name__, str(exc)[:320])
        for t in trace[1:]:
            print(Path(t.filename).name, t.lineno, t.name)
    else:
        raise AssertionError("proposal did not stop")
    pa.check_units(1, len(r.calls), r.calls, r.folder.glob("proposal-1-*"))
    bills = list(r.money.execute(
        "SELECT pool,charged,status,dispatch_state,pending,conflict FROM leases WHERE goal_id=?", (r.gid,)))
    assert len(history(r, r.scope)["participants"]) == len(r.calls) == len(bills) > 0
    assert sorted(tuple(x) for x in bills) == sorted(
        ("proposal", c["tokens"], "settled", "settled", 0, None) for c in r.calls)
    assert not any((r.folder / x).exists() for x in [
        "proposal-1.json", "trial-1.json", "decision-1.json", "approved-plan.json",
        "meta.json", "files", "acceptance.json", "verification-report.json"])
    assert not any(list((r.pr / d).glob("*")) for d in ("review-requests", "trial-requests"))
    print("Settled", len(r.calls), "calls", sum(c["tokens"] for c in r.calls),
          "tokens, zero pending. No trial, review, file, approval or acceptance.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    replay_stop(inspect(sys.argv[1], Path(sys.argv[2]).resolve(strict=True), sys.argv[3]))

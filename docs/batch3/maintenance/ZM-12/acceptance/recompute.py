"""Recalculate the three checkpoints, user-visible states and order continuity without an app."""
import json
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
BASE = "9ea2f2665c4bcb43d04f003e8775f49b590926c9"
API = "/api/stage-e/"


def verify(path):
    r = json.loads(path.read_bytes())
    assert r["criteria"] == sha256((HERE/"criteria.md").read_bytes()).hexdigest()
    assert r["app"]["exit"] == 0 and r["initial"] == dict(limit=1, goals=[])
    assert r["sourcesIntact"] and r["trialMatches"]
    assert not r["reviewDecision"] and not r["userAccepted"]
    posts = r["app"]["posts"]
    assert all(status == 200 for _, status in posts)
    assert posts.count([API+"personal-intake/selected", 200]) == 1
    assert posts.count([API+"project-shelf/reopen", 200]) == 2
    assert posts.count([API+"workspaces/"+r["goal"]+"/action", 200]) == 1
    phases = dict(author="等待工程作者", submitted="正在核对回件", restored="正在核对回件", review="等待独审")
    if r["revision"] == "399c0a9a5c6c20753aaea4de028a4ecde3c586ab":
        phases.update(submitted="工程回件待核对", restored="工程回件待核对")
    distinct = []
    for name in (*phases, "pause", "changed"):
        q = r[name]
        a = q["before"]
        assert a == q["after"] and a["orders"]["limit"] == 1
        task, = a["orders"]["goals"]
        assert task["goal"] == r["goal"]
        assert a["facts"]["order-1.json"] == r["order"]
        if name in phases:
            assert task["stage"] == phases[name]+" · 第 1 轮"
            if name != "restored":
                distinct.append(q)
        if name in ("author","submitted","restored"):
            assert "trial-1.json" not in a["facts"]
        else:
            assert a["facts"]["trial-1.json"] == r["trial"]
        if name in ("pause","changed"):
            assert "development-paused" in a["facts"]
            assert "attention" in q["phase"] or "暂停" in q["status"]
        if name in ("restored","review"):
            assert q["opened"] == dict(focusGoal=r["goal"], calls=0, remaining=0)
        assert q["changed"] == (name=="changed")
        assert q["applicationStatus"] == 200
        assert r["title"] in "".join(q["card"]) and r["title"] in "".join(q["details"])
        assert "核对原工程" in q["details"]
        print(name, task["stage"], q["view"], q["phase"], q["status"])
    assert set(r["candidate"]["received"]) == set(r["candidate"]["submitted"])
    assert {k for k,v in r["candidate"]["received"].items() if v!=r["candidate"]["submitted"][k]} == {
        "help.md", "i18n/zh-CN.json"}
    assert r["offline"]["aborted"] and r["offline"]["restored"] == 200
    assert any("核对" in s for s in r["offline"]["screen"])
    assert "旧单" in "".join(r["changed"]["details"]) and "旧单" in "".join(r["changed"]["card"])
    assert r["revoked"]["result"] == dict(items=[], blocked=1)
    assert r["distinctCards"] == len({tuple(q["card"]) for q in distinct})
    assert r["distinctStatuses"] == len({q["status"] for q in distinct})
    print("Distinct cards and statuses",r["distinctCards"],r["distinctStatuses"])
    if r["revision"] == BASE:
        assert r["distinctCards"] == r["distinctStatuses"] == 1
        assert all(q["status"]=="已交办" and q["phase"]=="recorded" for q in distinct)
    else:
        old = json.loads((HERE/"baseline/result.json").read_bytes())
        assert all(r[k]==old[k] for k in ("criteria", "candidate", "wish", "title"))
        assert r["distinctCards"] == r["distinctStatuses"] == 3
        for q in distinct:
            assert q["view"]=="view=progress" and "progress" in q["applicationFields"]
            assert q["status"] in "".join(q["card"]) and "第 1 轮" in q["status"]
        assert "等待工程作者" in r["author"]["status"]
        assert "作者已交回" in r["submitted"]["status"] and "打开原单" in r["submitted"]["status"]
        assert "等待独审员" in r["review"]["status"]
        assert "progress" not in r["pause"]["applicationFields"]


if __name__ == "__main__":
    assert not sys.flags.optimize
    verify(Path(sys.argv[1]))

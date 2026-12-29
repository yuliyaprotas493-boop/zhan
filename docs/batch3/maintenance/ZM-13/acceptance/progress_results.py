"""Cross-check a second ordinary-return run against the installed ZM-12 sample."""
import json
from pathlib import Path
import sys

from original import OLD, check


def verify(filename):
    check()
    payload = json.loads(Path(filename).read_bytes())
    for field in ("criteria", "initial", "wish", "title", "candidate", "trialMatches", "sourcesIntact",
                  "reviewDecision", "userAccepted", "distinctCards", "distinctStatuses"):
        assert payload[field] == OLD[field], field
    assert payload["app"]["exit"]==0
    assert OLD["goal"]!=payload["goal"]
    assert all(status==200 for _,status in payload["app"]["posts"])
    actions = [path.split("/")[-1] for path,_ in payload["app"]["posts"]]
    assert actions.count("selected")==1 and actions.count("reopen")==2
    assert actions.count("return")==3 and actions.count("continue")==0
    for k in ("author","submitted","restored","review","pause","changed"):
        item = payload[k]
        assert item["before"] == item["after"]
        order, = item["after"]["orders"]["goals"]
        assert item["after"]["orders"]["limit"] == 1 and order["goal"] == payload["goal"]
        assert order["stage"] == OLD[k]["before"]["orders"]["goals"][0]["stage"]
        for field in ("changed","phase","status","view","applicationStatus"):
            assert item[field]==OLD[k][field], (k,field)
        assert item["status"] in "".join(item["card"])
        assert item["status"] in "".join(item["details"])
        facts = item["before"]["facts"]
        assert facts["order-1.json"] == payload["order"]
        if k in ("author","submitted","restored"):
            assert "trial-1.json" not in facts
        else:
            assert facts["trial-1.json"] == payload["trial"]
        if k in ("review","restored"):
            assert item["opened"] == dict(focusGoal=payload["goal"], calls=0, remaining=0)
        if k in ("pause","changed"):
            assert "development-paused" in facts and "progress" not in item["applicationFields"]
        print(k, order["stage"], item["status"])
    assert payload["offline"]["aborted"] and payload["offline"]["restored"]==200
    assert "请勿重复交办" in "".join(payload["offline"]["screen"])
    assert all("旧单" in "".join(payload["changed"][place]) for place in ("card","details"))
    assert payload["revoked"]["result"]=={"items":[],"blocked":1}
    print("One goal, no continuation, three distinct states, disconnect, pause, changed wording, revocation")


if __name__ == "__main__":
    assert not sys.flags.optimize
    verify(sys.argv[1])

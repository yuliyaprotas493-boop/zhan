"""Offline ZM-13 record cross-check. Does not run a reviewer or submit any action."""
from hashlib import sha256
import json
from pathlib import Path
import sys

from original import HERE, OLD, check

API = "/api/stage-e/"
SHELF = API + "project-shelf/"


def compare(folder):
    check()
    candidate = json.loads((folder/"result.json").read_bytes())
    assert candidate["criteria"] == sha256((HERE/"criteria.md").read_bytes()).hexdigest()
    assert candidate["fixtureOnly"] and not candidate["ownerAccepted"] and not candidate["modelReview"]
    assert candidate["sourcesIntact"] and candidate["app"]["exit"] == 0
    assert all(candidate[k] == OLD[k] for k in ("wish", "title", "candidate", "initial"))
    assert candidate["goal"] != OLD["goal"]
    assert candidate["grantedCount"] == 1
    assert candidate["relay"] is True and candidate["handoffFields"] == ["preview", "relay", "session"]
    assert "返回并接收回件" in candidate["returnScreen"] and "确认返回个人空间" in candidate["returnScreen"]
    before = candidate["untilDelivery"]
    posts = candidate["app"]["posts"]
    assert all(code == 200 for _,code in posts)
    assert posts[:len(before)] == before
    assert before[-2:] == [[SHELF+"continue", 200], [API+"launch", 200]]
    assert before.count([API+"personal-intake/selected",200]) == 1
    assert not any("reopen" in call for call,_ in before)
    assert posts[len(before):] == [[SHELF+"reopen",200],[API+"launch",200]] + [
        [API+"workspaces/"+candidate["goal"]+"/"+name,200] for name in ("trial-copy","archive","proof")]
    for state, keyword in (("author", "作者"),("review", "独审"),("delivered", "有回件")):
        record = candidate[state]
        assert keyword in record["status"] and "打开原单继续核对" not in record["status"]
        assert (record["phase"]=="returned") == (state=="delivered")
        print(state, record["status"])
    raw = (folder/"fixture-check.json").read_bytes()
    assert sha256(raw).hexdigest() == candidate["fixture"]["log"]
    log = json.loads(raw)
    assert log["testOnly"] and not log["userAccepted"] and log["allBytesMatch"] and log["englishUnchanged"]
    assert log["keys"]==["paid","refunded"] and log["amount"]=="6.50" and log["round"]==1
    assert log["goal"] == candidate["goal"]
    assert log["original"] == OLD["candidate"]["received"]
    assert log["actual"] == log["expected"] == OLD["candidate"]["submitted"] == candidate["offline"]["files"]
    assert candidate["automatic"] == dict(verdict="PASS",task_passed=True,integrity_passed=True,
                                           automaticDeliveryCheck=True)
    assert candidate["fixture"]["receipts"] == candidate["offline"]["receipts"] == 5
    assert candidate["order"] == candidate["beforeDownloads"]["order-1.json"]
    assert candidate["trial"] == candidate["beforeDownloads"]["trial-1.json"]
    assert candidate["end"] == candidate["beforeOpen"] == dict(limit=1,
        goals=[dict(goal=candidate["goal"],stage="completed")])
    assert candidate["opened"] == dict(focusGoal=candidate["goal"],calls=0,remaining=0)
    assert candidate["offline"]["verified"] and candidate["offline"]["changedCount"] == 2
    assert set(candidate["downloads"]) == {"changes.zip","proof.zip","trial.zip"}
    print(candidate["revision"],candidate["goal"],"until delivery",len(before),"writes, no reopen")
    print("Only after delivery", "one reopen, three downloads, verified five fixture receipts, no owner acceptance")


if __name__ == "__main__":
    assert not sys.flags.optimize
    compare(Path(sys.argv[1]))

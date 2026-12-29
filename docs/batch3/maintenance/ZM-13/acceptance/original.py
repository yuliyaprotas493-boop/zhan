"""Check the provenance and the same-order handoff boundary from the recorded 399c0a9a run."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
SOURCE = "7fb87650a9395e6dcc81cece0254158060a00ac8"
PREFIX = "docs/batch3/maintenance/ZM-12/acceptance/candidate-399c0a9a/"
BASE = HERE/"baseline"
OLD = json.loads((BASE/"result.json").read_bytes())


def check():
    for entry in (BASE/"SHA256SUMS").read_text().splitlines():
        expected, name = entry.split()
        raw = (BASE/name).read_bytes()
        assert sha256(raw).hexdigest() == expected
        if "--source" in sys.argv:
            assert subprocess.check_output(["git", "show", SOURCE+":"+PREFIX+name], cwd=ROOT) == raw
    assert OLD["revision"] == "399c0a9a5c6c20753aaea4de028a4ecde3c586ab"
    assert OLD["package"] == "acfeded335c6572bcc424a0a0709bdbc4f592c383489aca028ba54a75142524d"
    posts = [p.rsplit("/",1)[-1] for p, code in OLD["app"]["posts"] if code == 200]
    assert posts.count("selected") == 1 and posts.index("return") < posts.index("reopen")
    assert "continue" not in posts and OLD["app"]["exit"] == 0
    for key in ("author", "submitted", "restored", "review"):
        point = OLD[key]
        before = point["before"]
        assert before == point["after"] and before["orders"]["limit"] == 1
        goal, = before["orders"]["goals"]
        assert goal["goal"] == OLD["goal"] == "g-0af0aeec7b"
        assert before["facts"]["order-1.json"] == OLD["order"]
        trial = before["facts"].get("trial-1.json")
        if key == "review":
            assert trial == OLD["trial"] and OLD["trialMatches"] and "等待独审" in goal["stage"]
        else:
            assert trial is None
        if key in ("submitted", "restored"):
            assert goal["stage"] == "工程回件待核对 · 第 1 轮" and "打开原单" in point["status"]
        print(OLD["goal"], key, goal["stage"], "trial", trial is not None, point["status"])
    assert OLD["restored"]["opened"] == dict(focusGoal=OLD["goal"], calls=0, remaining=0)
    assert OLD["sourcesIntact"] and not OLD["reviewDecision"] and not OLD["userAccepted"]


if __name__ == "__main__":
    assert not sys.flags.optimize
    check()

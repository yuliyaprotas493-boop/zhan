"""Reconcile Chromium downloads and presentation data with the independent audit."""
from pathlib import Path
from hashlib import sha256
import json
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
AUDIT = ROOT.parent/"round24-audit"


def read(p):
    return json.loads(p.read_bytes())


def check():
    if not __debug__:
        raise SystemExit("Enable assertions")
    subprocess.run([sys.executable,"-IB",str(AUDIT/"verify.py")],check=True)
    for file,digest in read(ROOT/"screens.json").items():
        assert sha256((ROOT/file).read_bytes()).hexdigest()==digest
    for n in range(15,21):
        case = ROOT/"workspace"/f"field{n}"
        assert (case/"test.log").read_text().strip().endswith("PASS")
        for row in (case/"script.sha256").read_text().splitlines():
            digest, name = row.split("  ")
            assert sha256((ROOT.parent/"round22-audit"/f"blind{n}"/name).read_bytes()).hexdigest()==digest
    labels = {"completed":"交接核对","inventory":"校验清单","duplicates":"文件查重","costs":"报价比较"}
    names = {"inventory":"SHA256SUMS","duplicates":"DUPLICATES.json","costs":"COSTS.json"}
    results = {}
    for tag in ("stopped",*labels):
        record = read(AUDIT/(tag+".json"))
        gid, = {entry["request"]["check"]["key"]["goal_id"] for entry in record["requests"]}
        root = ROOT/"orders"/gid
        event, order = read(root/"event.json"),read(root/"submit390/browser.json")
        assert order["goal"]==gid==event["goal"] and order["title"]==record["objective"]
        assert not order["external"] and not order["dialogs"] and not record["accepted"] and not event["accepted"]
        assert order["posts"] in (["/api/stage-e/goals"],["/api/stage-e/intent-preview","/api/stage-e/goals"])
        if tag=="stopped":
            pending=read(root/"pending390/browser.json")
            assert not event["reportNs"] and pending["goal"]==gid and not pending["posts"] and "60%" in pending["phase"]
            continue
        money=record["settlement"]
        assert money["steps"]==money["settled"]==6 and not any(money[k] for k in ("tokens","conflicts","unknown"))
        assert [len(w["requested"]) for w in record["waves"]]==[5,1,5] and len(record["requests"])==11
        assert record["status"]=="completed" and record["verification"]["automaticDeliveryCheck"] is True
        assert record["verification"]["verdict"]=="PASS" and event["version"]=="d8ae45b"
        assert order["clickNs"] < order["closedNs"] < event["reportNs"]
        expected = json.loads(record["handover"]) if tag=="completed" else {names[tag]:record["report"]}
        for width in (390,1366):
            dest = root/f"download{width}"
            view = read(dest/"browser.json")
            assert view["width"]==width and view["goal"]==gid and view["phase"].endswith("100%")
            assert not view["posts"] and not view["dialogs"] and view["external"]==0
            assert view["artifacts"] == {file:sha256(text.encode()).hexdigest() for file,text in expected.items()}
            assert all((dest/file).read_bytes()==text.encode() for file,text in expected.items())
        results[tag] = dict(label=labels[tag], goal=gid, firstMs=order["firstMs"],
                            elapsedMs=round((event["reportNs"]-order["clickNs"])/1e6))
    return results


if __name__=="__main__":
    for row in check().values():
        print(row["label"], row["goal"], "首次受理",row["firstMs"],"ms，至验证报告写入",row["elapsedMs"],"ms")

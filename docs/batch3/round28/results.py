"""Reverify each published delivery separately. None of these are blind trials."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys


HERE = Path(__file__).resolve().parent
BATCH = HERE.parent
VERIFY = BATCH.parents[1]/"scripts/zhan_change_proof.py"
CASES = (
    (12,23,"fold35",227), (13,23,"show35",218), (14,23,"ctrl35",219),
    (15,23,"copy36",215), (17,23,"arrow36",224),
    (18,25,"search37",235), (19,25,"top37",242), (20,25,"excess37",290),
    (21,28,"blank40",223), (22,27,"grow39",280), (23,28,"theme40",246)
)


def read(path):
    return json.loads(path.read_bytes())


def check():
    if not __debug__:
        raise SystemExit("Enable assertions")
    results = {}
    for n, batch, name, tokens in CASES:
        folder = BATCH/f"round{batch}"/name
        archive = folder/"proof.zip"
        exact = subprocess.check_output([sys.executable,"-IB",str(VERIFY),"--trusted",
                                         str(folder/"reviewer.json"),"verify",str(archive)])
        assert exact == (folder/"proof-verify.log").read_bytes(), name
        report = json.JSONDecoder().raw_decode(exact.decode())[0]
        original = (BATCH/"round22-audit"/f"blind{n}"/"wish.txt").read_bytes()
        sent = read(folder/"submit.log")
        assert (report["original"].encode()==original and sent["sha256"]==sha256(original).hexdigest()
                and sent["id"]==report["goal"] and sent["number"]==n and sent["status"]==200
                and sent["outside"]==0 and sent["posts"]==["goals"]), name
        budget = read(folder/"budget.json")
        charges = budget["rows"]
        assert (budget["goal"]==report["goal"] and budget["ownerAcceptance"] is False
                and budget["totals"]==dict(unknown_usage=0,settled=len(charges),spent=tokens)
                and len(charges)==(5 if n==23 else 2))
        assert all(r["status"]=="settled" and not r["pending"] and not r["conflict"] for r in charges)
        assert [r["charged"] for r in charges if r["pool"]=="proposal"] == [tokens]
        assert sum(r["charged"] for r in charges)==tokens and report["round"]==1 and report["evidence"]
        assert report["reviewSignatures"]==(7 if n==23 else 1)
        assert (report["manifest"] is not None)==(n==23)
        records = [read(folder/f"export{w}.json") for w in (390,1366)]
        assert records[0]["width"]==390 and dict(records[0],width=1366)==records[1]
        item = records[0]
        assert (item["post"]==[["POST","archive",200]] and not item["outside"] and item["restored"]
                and item["ownerAccepted"] is False and item["rehearsal"] and item["originals"]==36
                and item["files"]["changes.zip"]==report["package"] and item["trial"]==report["trial"]
                and sorted(item["changed"])==sorted(row["path"] for row in report["files"]))
        checks = (folder/"changes.sha256").read_text().splitlines()
        assert checks == [sha256(archive.read_bytes()).hexdigest()+"  proof.zip"]+[
            report["package"]+f"  export{w}/changes.zip" for w in (390,1366)]
        assert n not in results
        results[n]=dict(goal=report["goal"],tokens=tokens,files=len(item["changed"]),
                        checks=report["reviewSignatures"],trial=report["trial"],folder=name)
    assert len(set(r["trial"] for r in results.values()))==len(CASES)
    assert len(set(r["goal"] for r in results.values()))==len(CASES)
    return results


if __name__=="__main__":
    for number, row in check().items():
        print(number,row["folder"],row["goal"],row["tokens"],"tokens",row["files"],"files",row["checks"],"signatures")

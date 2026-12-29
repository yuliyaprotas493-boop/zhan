"""Verify this trial's measured evidence and, when present, the proposed review bounds."""
from pathlib import Path
import hashlib
import json
import re

here = Path(__file__).parent
folder = here / "trial-ff7d44aa"
ref = "ff7d44aa0f682ce0300699523b8a57a2099673ae28767d598471bf2e368ead42"
read = lambda p: (folder/p).read_text()
data = lambda p: json.loads(read(p))
assert data("inspect.json")["trial"] == data("inventory.json")["trial"] == ref
assert read("frozen.txt").strip() == "PASS" and len(list((folder/"frozen").glob("*.png"))) == 6
assert read("review.txt").splitlines() == ["320 []", "390 []", "1280 []"]
assert "forward 42 exact files" in read("rebuild.log") and "reverse 42 exact files" in read("rebuild.log")
assert "trial kit SHA-256 manifest entries matched 229" in read("rebuild.log")
assert data("input.json") == json.loads((here/"candidate-f071252/input.json").read_text())
print("trial",ref,"26 rows, 3 matching 一席, 4 matching 核验员, 6 matching 总")
for width in (320, 390, 1280):
    d = data(f"extra/{width}.json")
    assert not d["issues"] and d["finished"] and d["editable"]
    events = d["events"]
    assert ["directory",403] in events and ["retry",""] in events and events[-1] == ["disconnected"]
    rows = [e for e in events if e[0] == "profile id matched"]
    assert len(rows)==5 and all(e[3]==e[4] and e[-1] for e in rows)
    assert {e[1] for e in rows}=={f"文件核验员 {i}" for i in range(1,5)}
    q = {e[1]:sum(map(len,e[2].values())) for e in events if e[0]=="query"}
    assert q[""]==26 and q["一席"]==3 and q["核验员"]==4 and q["总"]==6 and q["待任命"]==0
    print(width, "identity verified", len(rows), "focus and scroll restored, 403 and recovery")
for f in folder.rglob("*"):
    if not f.is_file() or f.suffix not in {".txt",".json",".log"}:
        continue
    text = f.read_text()
    assert 0 < len(text.encode()) <= 524288 and text.strip() and "\0" not in text
    assert not re.search(r"/tmp/|/workspace/|/home/|Bearer |\.owner|\.identity|private[_ -]?key|cookie:|password|https?://",text,re.I)
print("no sensitive markers detected in text logs")
if (folder/"plan.json").exists():
    p = data("plan.json")
    assert p["trial"] == ref and hashlib.sha256((folder/"checks.txt").read_bytes()).hexdigest()==p["checks"]
    assert 1 <= p["calls"] == len(p["coverage"]) <= 8
    assert p["maxTotal"] == p["calls"]*4096 <=32768 and p["paidLimit"]==0 and p["maxOutput"]==256
    assert [n for section in p["coverage"] for n in range(section["first"],section["last"]+1)] == list(range(1,101))
    assert sorted({"candidate/"+f for section in p["coverage"] for f in section["files"]})==data("inventory.json")["changed"]
    print("100 changed lines, all three files, calls",p["calls"],"token limit",p["maxTotal"],"paid limit",p["paidLimit"])

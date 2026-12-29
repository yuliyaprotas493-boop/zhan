"""Read-only checks over archive_pair.py reports and the retained signed fourth case."""
import sys, json, hashlib, zipfile
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
root,kit=map(Path,sys.argv[1:])
def read(p):return json.loads(p.read_bytes())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
goal="g-af8b578604"
trial="ba89bfdca86281548b4d930d5a5335c5b508cfa4d4c360e85ca980c0e0b288bd"
path="src/stage-e-genui/v9/DiscussionSheet.tsx"
w=root/"work"
req=w/"private/trial-requests"/(trial+".json")
assert sha(req)==trial
pub=read(root.parent/"reviewer.json")
assert pub==read(req)["reviewer"]
rr=w/"private/review-requests/5486faf1e839cd15bc44134ecc6dd34e16688c5aa687b7247426fa767950dc42.json"
assert read(rr)["trial"]==trial and sha(rr)==rr.stem
Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub["public_key"])).verify(rr.with_suffix(".sig").read_bytes(),rr.read_bytes())
out=w/"goals"/goal/"files"/"work"/goal/"candidate"/path
assert read(rr)["check"]["output_sha256"]==sha(out)==read(req)["outputs"]["candidate/"+path]
assert not (w/"goals"/goal/"acceptance.json").exists()
f=root/"export390"/"changes.zip"
expected=sha(f)
assert read(f.parent/"result.json")["files"]["changes.zip"]==expected
with zipfile.ZipFile(f) as z:
    assert sorted(z.namelist())==sorted(["修改前/"+path,"修改后/"+path,"如何试用.txt"])
    assert z.read("修改前/"+path)==(root/"src"/path).read_bytes()
    assert z.read("修改后/"+path)==out.read_bytes()
print("Original ZIP and raw reviewed output matched",expected,sha(out))
for folder,status in [("parallel-before",[200,409]),("parallel-queue",[200,200]),("audit-pair-02e8855",[200,200])]:
    p=root/folder/"report.json"
    d=read(p)
    assert d["goal"]==goal and d["trial"]==trial and not d["accepted"] and d["unchanged"]==33
    assert [x["width"] for x in d["results"]]==[390,1366]
    assert [x["status"] for x in d["results"]]==status
    print(folder,sha(p),d)
    for x in d["results"]:
        assert x["posts"]==1 and not x["outside"] and x["sha256"]==(expected if x["status"]==200 else None)
bundle=kit.parent/"zhan-v9-02e8855.zip"
with zipfile.ZipFile(bundle) as z:
    files=[n for n in z.namelist() if not n.endswith("/")]
    assert len(files)==len(set(files))
    assert {str(p.relative_to(kit.parent)) for p in kit.rglob("*") if p.is_file()}==set(files)
    assert all(z.read(n)==(kit.parent/n).read_bytes() for n in files)
print("Independent manual release contents",read(kit/"manifest.json")["revision"],sha(bundle),len(files))

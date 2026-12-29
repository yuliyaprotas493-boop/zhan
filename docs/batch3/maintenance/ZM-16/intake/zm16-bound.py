"""Reproduce the proposed bytes with the installed deterministic compiler. No signature or submission."""
import os,sys,json,tarfile,subprocess
from io import BytesIO
from pathlib import Path
from hashlib import sha256

root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/"zhan-project-f8aff785/zhan-project/backend"))
from stage_e.work_site import catalogue, materials
from stage_e.revision_edits import revision_edits
from stage_e.change_set import compile_changes, patches
from batch2_protocol import digest
os.umask(0o077)
revision=sys.argv[1]
out=root/sys.argv[2]
out.mkdir()
base=json.loads((root/"zm16-before.json").read_bytes())
issued=json.loads((root/"zm16-opening/sent.json").read_bytes())
def git(*a):return subprocess.check_output(["git",*a],cwd="/opt/zhan-history/site-11")
assert git("rev-parse",revision).decode().strip()==revision
assert git("merge-base",base["revision"],revision).decode().strip()==base["revision"]
orig=root/"zm16-sources"
inv=catalogue(base["originals"])
assert len(inv)==55
changes=git("diff","--name-only",base["revision"],revision).decode().splitlines()
assert 1<=len(changes)<=base["authoringLimit"]==4
assert set(changes)<=base["originals"].keys()
p=out/"candidate"
p.mkdir()
with tarfile.open(fileobj=BytesIO(git("archive",revision,base["sourceFolder"]))) as arc:
    for m in arc:
        if m.isdir(): continue
        assert m.isfile() and m.name in base["originals"]
        dst=p/m.name
        dst.parent.mkdir(parents=True,exist_ok=True)
        with dst.open("xb") as stream:
            stream.write(arc.extractfile(m).read())
sources=materials(orig,base["originals"])
files=materials(p)
assert files.keys()==sources.keys()
edits=revision_edits(orig,inv,p)
jobs=compile_changes(orig,inv,edits,limit=4)
patch=patches(orig,inv,jobs)["forward"].encode()
hashes={j["output"].removeprefix("candidate/"):j["expected_sha256"] for j in jobs}
assert sorted(hashes)==changes
for name,raw in files.items():
    assert sha256(raw).hexdigest()==hashes.get(name,base["originals"][name])
data=dict(sha=revision,source=base["revision"],inputs=55,goal=issued["goal"],order=issued["ticket"],
          liveDispatch=False,accepted=False,edits=digest(edits),patch=sha256(patch).hexdigest(),bytes=len(patch),outputs=hashes)
(out/"change.patch").write_bytes(patch)
(out/"bound.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
print(json.dumps(data,ensure_ascii=False))

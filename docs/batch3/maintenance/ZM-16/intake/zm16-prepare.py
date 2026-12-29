"""Freeze the user-facing scope of our maintenance order. Only public identity files."""
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
import json,os,subprocess

os.umask(0o077)
base=Path(__file__).resolve().parent
ref="f8aff785b73ae9bdb9d6e6f9e7421ada5cb565ff"
sha=lambda raw:sha256(raw).hexdigest()
git=lambda *args:subprocess.check_output(["git",*args],cwd="/opt/zhan-history/site-11")
assert git("rev-parse",ref).decode().strip()==ref
bundle=base/"zhan-project-f8aff785"
archive=bundle/"zhan-project-f8aff785.zip"
assert sha(archive.read_bytes())=="44c747c7ec1054493516007c14f20ce3f408ffd05981c43c3779af1cdb31bfe7"
with ZipFile(archive) as kit:
    assert len(kit.namelist())==len(set(kit.namelist()))==259
    for name in kit.namelist():
        entry=bundle/name
        assert not entry.is_symlink() and entry.is_file() and entry.read_bytes()==kit.read(name)
    assert json.loads(kit.read("zhan-project/manifest.json"))["revision"]==ref
def same(path,raw):
    if not path.exists():
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open("xb") as stream:stream.write(raw)
    assert path.is_file() and not path.is_symlink() and path.read_bytes()==raw
brief=git("show",ref+":docs/batch3/maintenance/ZM-16/wish.txt")
assert sha(brief)=="9a5da88ec2beea13641fb3dac52d7ff25b905591cc412a0a7d11e2aac7d4ec80"
same(base/"zm16-wish.txt",brief)
path="src/stage-e-genui/v9"
src=base/"zm16-sources"
inputs={}
for name in git("ls-tree","-r","-z","--name-only",ref,"--",path).decode().rstrip("\0").split("\0"):
    assert name.startswith(path+"/") and name.endswith((".ts",".tsx",".css",".md"))
    raw=git("show",ref+":"+name)
    raw.decode("utf-8")
    same(src/name,raw)
    inputs[name]=sha(raw)
assert len(inputs)==55 and {str(f.relative_to(src)) for f in src.rglob("*") if f.is_file()}==inputs.keys()
ids={}
for role,member,family,expect in [
    ("engineer","author-gpt-maintenance","gpt","e07106e011e524bde98da1f21974ddde4d456724ba3e96fc74da05b4b7440bf1"),
    ("reviewer","audit-qwen3-maintenance","qwen3-4b","a83646d13ec5e3d194b5d4ff8dd3ac9c7d87f85ae0421097fa471026139b1e17")]:
    raw=(base/("zm16-"+role+"-public.json")).read_bytes()
    assert sha(raw)==expect
    d=json.loads(raw)
    assert set(d)=={"member","instance","family","public_key"}
    assert d["member"]==member and d["family"]==family and d["instance"].startswith(role+"-")
    ids[role]=expect
criteria=Path("/workspace/scratch/zm16-inbox-qa/freeze.md").read_bytes()
assert sha(criteria)=="43716c6fc3df04478fa2d03e338b56dfcf860bedd14b4f7431249fc7efb70550"
same(base/"zm16-criteria.md",criteria)
p=base/"zm16-before.json"
before=dict(case="ZM-16",revision=ref,package=sha(archive.read_bytes()),orders=1,authoringLimit=4,sourceFolder=path,
            ownerAccepted=False,liveDispatch=False,identities=ids,wish=sha(brief),qa=sha(criteria),originals=inputs)
same(p,json.dumps(before,ensure_ascii=False,indent=2).encode()+b"\n")
print(len(inputs),sum(f.stat().st_size for f in src.rglob("*") if f.is_file()),sha(p.read_bytes()))

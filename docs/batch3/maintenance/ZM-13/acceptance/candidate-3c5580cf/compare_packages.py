"""Cross-check the two complete Linux project ZIPs without launching either."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from zipfile import ZipFile

PACKAGES = [
    ("5e6f8ae6e54ce959a4ae97f2dbac5de119d4a513","989741295bdd14400b78342f028ff1e94523b31752ca1fa7b951cfaeea0c819a"),
    ("3c5580cf8ccd81fd7c6495ae592da3de5cce5c66","4010d58d603b6763c0de0d4c6cab77b93e829af3d9db7010bfe0a8c3c5e5bdd5"),
]


def read(filename, rev, digest):
    assert sha256(Path(filename).read_bytes()).hexdigest()==digest
    with ZipFile(filename) as z:
        assert len(set(z.namelist()))==len(z.infolist())
        assert all(name.startswith("zhan-project/") for name in z.namelist())
        assert not any(info.is_dir() for info in z.infolist())
        content = {n.removeprefix("zhan-project/"): z.read(n) for n in z.namelist()}
        attrs = {i.filename:i.external_attr for i in z.infolist()}
    manifest = json.loads(content["manifest.json"])
    assert manifest["revision"]==rev
    assert manifest["sha256"]=={k:sha256(v).hexdigest() for k,v in content.items() if k!="manifest.json"}
    print(rev,digest,len(content),"members",len(manifest["sha256"]),"verified entries")
    return content, attrs, manifest


def main(old, new):
    before, attrs, a = read(old,*PACKAGES[0])
    after, newer, b = read(new,*PACKAGES[1])
    assert before.keys()==after.keys() and attrs==newer
    changed = sorted(name for name,raw in before.items() if raw!=after[name])
    assert changed==["README.md","manifest.json"]
    assert set(a)==set(b) and {k for k in a if a[k]!=b[k]}=={"revision","sha256"}
    assert {k for k in a["sha256"] if a["sha256"][k]!=b["sha256"][k]}=={"README.md"}
    assert "返回并接收回件" in after["README.md"].decode()
    for k in changed:
        print(k,sha256(before[k]).hexdigest(),sha256(after[k]).hexdigest())
    print(len(before)-len(changed),"identical files, no additions, deletions or external attribute changes")


if __name__=="__main__":
    assert not sys.flags.optimize
    main(*sys.argv[1:])

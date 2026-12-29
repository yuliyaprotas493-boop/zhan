"""Offline package inventory. Arguments are the two extracted zhan-project folders."""
from pathlib import Path
from hashlib import sha256
from zipfile import ZipFile
import json, os, sys

def digest(b):
    return sha256(b).hexdigest()

def check(root, revision, expected):
    archive,=root.parent.glob("*.zip")
    assert digest(archive.read_bytes())==expected
    with ZipFile(archive) as z:
        names=[n for n in z.namelist() if not z.getinfo(n).is_dir()]
        assert len(set(names))==len(names)==259
        manifest=z.read("zhan-project/manifest.json")
        m=json.loads(manifest)
        assert m["revision"]==revision
        inventory=dict(m["sha256"],**{"manifest.json":digest(manifest)})
        assert {"zhan-project/"+p for p in inventory}==set(names)
        assert {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}==set(inventory)
        for name,h in inventory.items():
            path=root/name
            assert path.resolve().is_relative_to(root) and not path.is_symlink()
            raw=z.read("zhan-project/"+name)
            assert raw==path.read_bytes() and digest(raw)==h
        assert all(os.access(root/path,os.X_OK) for path in ["start.py",*m["binaries"]])
    return dict(revision=revision,archive=expected,archiveBytes=archive.stat().st_size,
                manifest=digest(manifest),verifiedFiles=len(inventory),binaries=len(m["binaries"]))

if __name__=="__main__":
    assert len(sys.argv)==3 and not sys.flags.optimize
    frozen=json.loads(Path(__file__).with_name("frozen.json").read_bytes())
    print(json.dumps([
        check(Path(sys.argv[1]).resolve(),frozen["baseline"],frozen["sha256"]),
        check(Path(sys.argv[2]).resolve(),"f2b2b03e5c0493195a7198929e069bdb9d0665dd",
              "c9358718e4f95fa5904f84568500c247a352c3b091d1eea3ba49f73c9f312396")
    ],indent=2))

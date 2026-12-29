"""Read-only check of the exact candidate ZIP, installed files and named Git sources."""
from pathlib import Path
from hashlib import sha256
from zipfile import ZipFile
import sys,json,subprocess

if not __debug__: raise SystemExit("Run with assertions enabled.")
expected="f507c382b396b50247e40fe0e4335b98ccf8c176c3d0e6eeb6f900021687a9ac"
rev="9bc89ff6d42803967b424368696c5cbb0596a9f9"
archive,kit,repo=(Path(x).resolve(strict=True) for x in sys.argv[1:])
sha=lambda b:sha256(b).hexdigest()
assert sha(archive.read_bytes())==expected
manifest=(kit/"manifest.json").read_bytes()
info=json.loads(manifest)
assert info["revision"]==rev and not kit.is_symlink()
records=dict(info["sha256"],**{"manifest.json":sha(manifest)})
assert set(records)=={str(x.relative_to(kit)) for x in kit.rglob("*") if not x.is_dir()}
with ZipFile(archive,"r") as z:
    names=[x.filename for x in z.infolist() if not x.is_dir()]
    assert len(names)==len(records)==len(set(names))
    assert set(names)=={"zhan-project/"+s for s in records}
    for member,h in records.items():
        installed=kit/member
        assert installed.resolve()==installed and installed.is_file() and not installed.is_symlink()
        body=z.read("zhan-project/"+member)
        assert sha(body)==h and installed.read_bytes()==body
sources={name:name for name in ("backend/members/studio.py","backend/stage_e/continued_projects.py",
    "backend/stage_e/personal_intake.py","backend/stage_e/project_commission.py",
    "backend/stage_e/project_continuation.py","backend/stage_e/project_server.py",
    "backend/stage_e/workspace_switch.py","backend/orca/stage_e_mount.py",
    "backend/stage_e/development_intake.py","backend/stage_e/owner_return.py","backend/stage_e/project_shelf.py",
    "backend/stage_e/text_programs.py","backend/stage_e/text_scope.py","backend/stage_e/text_service.py")}
sources.update({"README.md":"docs/batch3/maintenance/README-project.md","start.py":"scripts/zhan_project.py"})
with subprocess.Popen(["git","--no-optional-locks","-C",str(repo),"cat-file","--batch"],
        stdin=subprocess.PIPE,stdout=subprocess.PIPE) as git:
    for packaged,source in sources.items():
        git.stdin.write((rev+":"+source+"\n").encode()); git.stdin.flush()
        _,kind,size=git.stdout.readline().split()
        assert kind==b"blob"
        data=git.stdout.read(int(size))
        assert git.stdout.read(1)==b"\n" and sha(data)==records[packaged],packaged
    git.stdin.close()
    assert git.wait()==0
print(json.dumps(dict(revision=rev,zip_sha256=expected,manifest_sha256=sha(manifest),
                      zip_and_installation_files=len(records),git_sources=sources),
                 indent=2,sort_keys=True))

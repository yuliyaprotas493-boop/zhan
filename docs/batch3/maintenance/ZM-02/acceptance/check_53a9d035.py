"""Check trial, Git scope, rollback, independent frontend builds and both local releases."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BASE = "24f9fc391e8ec0e8e70b1a459df42c98e4830853"
CANDIDATE = "39940691094d2838c5a2c5b16289a14afe55d377"
TRIAL = "53a9d035b48eb5527c91aec8510cfeec48f44d73a995b652a6a0fcb2a45bf3a3"
V9 = "src/stage-e-genui/v9"
CHANGED = V9 + "/SpaceViews.tsx"
DIST = "dist-stage-e-genui"


def digest(raw):
    return sha256(raw).hexdigest()


def git(*args):
    return subprocess.check_output(["git", *args], cwd=HERE.parents[4])


def files(folder):
    result = {}
    for item in sorted(folder.rglob("*")):
        assert not item.is_symlink()
        if not item.is_dir():
            assert item.is_file()
            result[item.relative_to(folder).as_posix()] = item.read_bytes()
    return result


def hashes(tree):
    return {name: digest(raw) for name, raw in tree.items()}


def kit(folder, rev, assets):
    manifest = json.loads((folder / "manifest.json").read_bytes())
    assert manifest["revision"] == rev
    items = files(folder)
    manifest_hash = digest(items.pop("manifest.json"))
    assert len(items) == 237 and hashes(items) == manifest["sha256"]
    assert files(folder / DIST) == assets
    print("release", rev, "manifest", manifest_hash, len(items), "files + manifest")
    print("rebuilt", json.dumps(hashes(assets), sort_keys=True))
    return {k: v for k, v in items.items() if not k.startswith(DIST + "/")}


def compare(lab, oldkit):
    assert __debug__
    inspect = json.loads((lab / "inspect.json").read_bytes())
    assert inspect["trial"] == TRIAL and inspect["round"] == 1
    assert inspect["original"] == (HERE / "frozen/wish.txt").read_text().rstrip("\n")
    print("trial", TRIAL, "round", inspect["round"], "wish matched")
    assert git("rev-parse", CANDIDATE + "^").decode().strip() == BASE
    assert git("diff", "--name-only", BASE, CANDIDATE).decode().splitlines() == [CHANGED]
    before, after = files(lab / "source"), files(lab / "tested")
    assert after == files(lab / "expected")
    assert before.keys() == after.keys() and len(after) == 44
    for rev, tree in [(BASE, before), (CANDIDATE, after)]:
        names = git("ls-tree", "-r", "--name-only", rev, V9).decode().splitlines()
        assert tree == {k: git("show", rev + ":" + k) for k in names}
        print("archive", rev, digest(git("archive", rev, V9)), len(tree), "exact files")
    assert [name for name in before if before[name] != after[name]] == [CHANGED]
    assert inspect["outputs"] == {"candidate/" + CHANGED: digest(after[CHANGED])}
    print(CHANGED, digest(before[CHANGED]), "->", digest(after[CHANGED]))
    patch = git("diff", "--full-index", BASE, CANDIDATE, "--", V9)
    assert patch == (lab / "candidate.patch").read_bytes()
    assert files(lab / "forward") == after and files(lab / "rollback") == before
    print("git diff --full-index", digest(patch), "forward / reverse matched")
    unchanged = kit(oldkit, BASE, files(lab / "build" / DIST))
    assert kit(lab / "zhan-project", CANDIDATE, files(lab / "verified-candidate")) == unchanged
    print(len(unchanged), "files outside dist (excluding manifest) byte-identical")
    assert files(lab / "output/rollback") == files(HERE / "baseline/frozen")
    print("rollback screenshots + FAIL matched baseline")


if __name__ == "__main__":
    compare(*map(Path, sys.argv[1:]))

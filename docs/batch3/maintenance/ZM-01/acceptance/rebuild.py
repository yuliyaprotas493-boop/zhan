"""Bind an inspected trial to a frozen source archive and independently rebuild the user interface."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ref = "ff7d44aa0f682ce0300699523b8a57a2099673ae28767d598471bf2e368ead42"
old = "ac31bf4d9c38f37b1b25c25167989ae9ff93ceb6"
candidate = "f071252ce24d13dbf1a81683ed34e041c99f2ce3"
raw, original, inspected, lab, kit = map(Path, sys.argv[1:])
here = Path(__file__).parent
sha = lambda b: hashlib.sha256(b).hexdigest()
doc = json.loads(raw.read_bytes())
assert sha(raw.read_bytes()) == ref and doc["goal"] == "g-1d84e83a85" and doc["round"] == 1
assert doc["original"] == (here / "frozen/wish.txt").read_text().rstrip("\n")
assert doc["submission"]["engineer"]["family"] == "gpt" and doc["reviewer"]["family"] == "qwen3-4b"
assert doc["reviewer"]["member"] == "audit-qwen3-v9"
print("trial", ref, "goal", doc["goal"], "round", doc["round"])
print("original", doc["original"])
print("inspect", "gpt", "qwen3-4b", "first mandate", doc["submission"]["mandate"])
print("baseline", old, "candidate", candidate)


def tree(folder):
    assert not any(f.is_symlink() for f in folder.rglob("*"))
    return {f.relative_to(folder).as_posix(): sha(f.read_bytes()) for f in folder.rglob("*") if f.is_file()}


def expected(rev):
    keys = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", rev, "src/stage-e-genui/v9"]).decode()
    return {k: sha(subprocess.check_output(["git", "show", f"{rev}:{k}"])) for k in keys.splitlines()}


before, after = tree(original), tree(inspected)
assert len(before) == len(after) == 42 and before.keys() == after.keys()
assert before == expected(old) == doc["sources"] and after == expected(candidate)
changed = {"candidate/"+k: v for k, v in after.items() if before[k] != v}
assert changed == doc["outputs"] and len(changed) == 3
print("all 42 originals and all 42 inspected files byte-matched, outputs", json.dumps(changed, sort_keys=True))
patch = doc["patch"].encode()
copy = lab / "roundtrip"
shutil.copytree(original, copy)
print("patch", sha(patch))
for direction, truth in [([], after), (["--reverse"], before)]:
    subprocess.run(["git", "apply", "--check", *direction, "-"], input=patch, cwd=copy, check=True)
    subprocess.run(["git", "apply", *direction, "-"], input=patch, cwd=copy, check=True)
    assert tree(copy) == truth
    print("reverse" if direction else "forward", len(truth), "exact files")
build = lab / "build"
build.mkdir()
archive = subprocess.check_output(["git", "archive", old, "src", "tsconfig.json", "package.json",
                                   "vite.stage-e-genui.config.ts", "stage-e-genui.html"])
subprocess.run(["tar", "-xf", "-"], input=archive, cwd=build, check=True)
shutil.copytree(inspected, build, dirs_exist_ok=True)
shutil.copytree("/opt/zhan-history/site-11/node_modules", build/"node_modules", symlinks=True)
subprocess.run(["node", "node_modules/vite/bin/vite.js", "build", "--config", "vite.stage-e-genui.config.ts"],
               cwd=build, check=True)
dist = "dist-stage-e-genui"
assert tree(build/dist) == tree(kit/dist)
print("rebuilt static files", json.dumps(tree(build/dist), sort_keys=True))
trialkit = lab / "trialkit"
shutil.copytree(kit, trialkit, ignore=shutil.ignore_patterns(dist))
shutil.copytree(build/dist, trialkit/dist)
manifest = json.loads((trialkit / "manifest.json").read_bytes())
contents = tree(trialkit)
del contents["manifest.json"]
assert manifest["revision"] == candidate and contents == manifest["sha256"]
print("trial kit SHA-256 manifest entries matched", len(contents))

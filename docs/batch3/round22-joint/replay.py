"""Verify three known deliveries, test one isolated build, and restore the exact baseline."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import zhan_change_proof as proof

BASE = "87f44477a7b50bc913c79439b01b572b52e7801b"
TESTS = "e849b7cbaac8db14c8aab0b9e176d6a8e424a7eb"
V9 = "src/stage-e-genui/v9"
BINS = ("core-rust/target/release/console-core", "runtime-rust/target/release/gen-runtime",
        "genkernel-rust/target/release/genkernel")
CASES = (
    ("tap-return", "touch31", "f4333e707b5ef9238428a7f81d8a1184c2b0b065a13888be65b68b083c48ca89"),
    ("theme-reader", "theme31", "0d1223c810aac9ffcc5bc9a2968a36ca7174da784d9fcb8005e63cd51807ad89"),
    ("group-counts", "groups31", "962a2d32f0ac87a8a6925f4d270354835b397d0e6c6fb6374e0ddce3df5551a0"),
)


def digest(raw):
    return sha256(raw).hexdigest()


def git(*args):
    return subprocess.check_output(["git", "-C", ROOT, *args])


def snapshot(tree):
    return {p.relative_to(tree).as_posix(): p.read_bytes() for p in sorted((tree / V9).rglob("*")) if p.is_file()}


def verify(directory, original):
    changes, checks = {}, {}
    for tag, reviewer, pinned in CASES:
        key = proof._read(directory / f"zhan-reviewer-{reviewer}.json", 4096)
        assert digest(key) == pinned
        bundle = directory / f"zhan-{tag}-proof.zip"
        records = proof._load(bundle)
        summary = proof.verify(records, json.loads(key, object_pairs_hook=proof._identity))
        signed = json.loads(records["trial.json"])
        assert signed["sources"] == {path: digest(raw) for path, raw in original.items()}
        export = json.loads(git("show", f"{TESTS}:docs/batch3/round22/{reviewer}/export390.json"))
        assert summary["trial"] == export["trial"] and summary["package"] == export["files"]["changes.zip"]
        item, = summary["files"]
        path = item["path"]
        assert path in original and path not in changes and export["changed"] == [path]
        with ZipFile(BytesIO(records["changes.zip"])) as change:
            old = change.read("修改前/" + path)
            new = change.read("修改后/" + path)
        assert old == original[path] and old != new
        assert digest(old) == item["before"] and digest(new) == item["after"]
        changes[path] = old, new
        checks[reviewer] = dict(sources=len(original), bundle=digest(bundle.read_bytes()), key=pinned, **summary)
    return checks, changes


def build(tree, tools, kit, output):
    shutil.copytree(tools / "node_modules", tree / "node_modules", symlinks=True)
    for name in BINS:
        dest = tree / "backend" / name
        dest.parent.mkdir(parents=True)
        shutil.copy2(tools / "backend" / name, dest)
    archive = kit.parent / "joint.zip"
    commands = [
        ["node", "node_modules/typescript/bin/tsc", "--version"],
        ["node", "node_modules/typescript/bin/tsc", "--noEmit", "--allowImportingTsExtensions", "--skipLibCheck",
         "--module", "ESNext", "--moduleResolution", "bundler", "--jsx", "react-jsx", "--target", "ES2022",
         "--types", "vite/client", "src/stage-e-genui/standalone.tsx"],
        ["node", "node_modules/vite/bin/vite.js", "build", "--config", "vite.stage-e-genui.config.ts"],
        [sys.executable, "-IB", "scripts/zhan_local_kit.py", "--root", ".", "--output", "../joint.zip"],
    ]
    with (output / "build.log").open("x") as log:
        for command in commands:
            print("+", *command, file=log, flush=True)
            subprocess.run(command, cwd=tree, check=True, stdout=log, stderr=subprocess.STDOUT)
    with ZipFile(archive) as z:
        z.extractall(kit.parent)
    manifest = json.loads((kit / "manifest.json").read_bytes())
    assert manifest["revision"] == BASE
    for name, expected in manifest["sha256"].items():
        data = (kit / name).read_bytes()
        assert digest(data) == expected
        if name.startswith("dist-stage-e-genui/"):
            assert data == (tree / name).read_bytes()
    return dict(zip=digest(archive.read_bytes()), files=len(manifest["sha256"]),
                web={k: v for k, v in manifest["sha256"].items() if k.startswith("dist-stage-e-genui/")})


def tests(temp, kit, output):
    audit = temp / "spec"
    runs = [(f"check{n}", f"blind{n}/check.py") for n in (9, 10, 11)] + [
        ("accessibility", "blind10/ax_check.py"), ("groups", "manual-2cd3940/stable.py"),
        ("touch", "controls31/gesture.py", "320"), ("wide", "wide.py")]
    files = {run[1] for run in runs} | {f"blind{n}/localui.py" for n in (9, 10, 11)} | {"manual-2cd3940/device.py"}
    hashes = {}
    for name in sorted(files):
        data = ((HERE / name).read_bytes() if name == "wide.py" else
                git("show", f"{TESTS}:docs/batch3/round22-audit/{name}"))
        dest = audit / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        dest.write_bytes(data)
        hashes[name] = digest(data)
    results = {}
    for name, script, *args in runs:
        print(name, flush=True)
        folder = output / name
        folder.mkdir()
        with (folder / "result.log").open("xb") as log:
            code = subprocess.call([sys.executable, "-B", audit / script, kit, *args], cwd=folder,
                                   stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=90)
        results[name] = code
    return dict(exit=results, scripts=hashes)


def run(args):
    args.output.mkdir()
    names = git("ls-tree", "-r", "--name-only", BASE, "--", V9).decode().splitlines()
    original = {name: git("show", BASE + ":" + name) for name in names}
    assert len(original) == 36
    checks, changes = verify(args.downloads, original)
    report = dict(baseline=BASE, testsRevision=TESTS, verified=checks)
    with TemporaryDirectory() as tmp:
        temp = Path(tmp)
        tree = temp / "baseline"
        kit = temp / "zhan-local"
        git("worktree", "add", "--quiet", "--no-checkout", "--detach", tree, BASE)
        try:
            subprocess.run(["git", "restore", "--source=" + BASE, "--worktree", "--", "stage-e-genui.html",
                            "vite.stage-e-genui.config.ts", "scripts/zhan_local_kit.py", "package.json",
                            "src/stage-e-genui"], cwd=tree, check=True)
            assert snapshot(tree) == original
            for name, (_, new) in changes.items():
                (tree / name).write_bytes(new)
            applied = original | {name: new for name, (_, new) in changes.items()}
            assert snapshot(tree) == applied
            report["build"] = build(tree, args.tools, kit, args.output)
            report["tests"] = tests(temp, kit, args.output)
            assert snapshot(tree) == applied
            for name, (old, _) in reversed(changes.items()):
                (tree / name).write_bytes(old)
            restored = snapshot(tree)
            assert restored == original
            report["files"] = {name: [digest(d[name]) for d in (original, applied, restored)] for name in names}
        finally:
            git("worktree", "remove", "--force", tree)
    (args.output / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    assert not any(report["tests"]["exit"].values()), report["tests"]["exit"]


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without Python optimization")
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("downloads", "tools", "output"):
        parser.add_argument(name, type=Path)
    os.environ.pop("PYTHONPATH", None)
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    run(parser.parse_args())

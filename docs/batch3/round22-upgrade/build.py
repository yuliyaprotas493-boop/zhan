"""Assemble two local rehearsal kits from pinned Git files and existing build tools."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[3]
OLD = "e2aab1b61b35e998fdecc1a1045a086510700450"
NEW = "d80b34ce3738f9c4393c818c4e4e9275bad1a2cb"
BINS = ("core-rust/target/release/console-core", "genkernel-rust/target/release/genkernel",
        "runtime-rust/target/release/gen-runtime")


def build(rev, tools, dest):
    with TemporaryDirectory() as tmp:
        tree = Path(tmp) / "base"
        git = ["git", "-C", ROOT, "worktree"]
        subprocess.run([*git, "add", "--quiet", "--no-checkout", "--detach", tree, rev], check=True)
        try:
            subprocess.run(["git", "restore", "--source=" + rev, "--worktree", "--", "stage-e-genui.html",
                            "vite.stage-e-genui.config.ts", "package.json", "scripts/zhan_local_kit.py",
                            "src/stage-e-genui", "backend/runtime-rust", "backend/stage-e-json-rust"],
                           cwd=tree, check=True)
            shutil.copytree(tools / "node_modules", tree / "node_modules", symlinks=True)
            for rel in BINS:
                if rel.startswith("runtime-rust") and rev == OLD:
                    subprocess.run(["cargo", "build", "--quiet", "--release", "--offline",
                                    "--manifest-path", "backend/runtime-rust/Cargo.toml"], cwd=tree, check=True)
                    continue
                path = tree / "backend" / rel
                path.parent.mkdir(parents=True)
                shutil.copy2(tools / "backend" / rel, path)
            subprocess.run(["node", "node_modules/vite/bin/vite.js", "build", "--config",
                            "vite.stage-e-genui.config.ts"], cwd=tree, check=True, stdout=subprocess.DEVNULL)
            archive = dest / (rev[:7] + ".zip")
            subprocess.run([sys.executable, "-IB", "scripts/zhan_local_kit.py", "--root", ".", "--output", archive],
                           cwd=tree, check=True, stdout=subprocess.DEVNULL)
            with ZipFile(archive) as z:
                manifest = json.loads(z.read("zhan-local/manifest.json"))
                assert manifest["revision"] == rev
                for name, digest in manifest["sha256"].items():
                    assert sha256(z.read("zhan-local/" + name)).hexdigest() == digest
            print(json.dumps(dict(revision=rev, sha256=sha256(archive.read_bytes()).hexdigest(),
                                  files=len(manifest["sha256"])), ensure_ascii=False), flush=True)
        finally:
            subprocess.run([*git, "remove", "--force", tree], check=True)


if __name__ == "__main__":
    tools, dest = [Path(p).resolve() for p in sys.argv[1:]]
    dest.mkdir(mode=0o700)
    for version in (OLD, NEW):
        build(version, tools, dest)

"""Run a check against the selected git objects without checking out a branch."""
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile


def main(commit, target, *args):
    here = Path(__file__).resolve().parent
    assert target in {"projection", "browser", "signed"}
    assert re.fullmatch("[a-f0-9]{8,40}", commit)
    sha = subprocess.check_output(["git", "rev-parse", "--verify", commit + "^{commit}"], text=True).strip()
    print("Source", sha, "check", target, flush=True)
    sources = ["backend", "docs/batch2/ports.json", "bots"]
    if target == "browser":
        sources += ["src/stage-e-genui/v9", "tsconfig.json"]
    with tempfile.TemporaryDirectory(dir=here) as directory:
        archive = subprocess.check_output(["git", "archive", sha, *sources])
        subprocess.run(["tar", "-x", "-C", directory], input=archive, check=True)
        if target == "browser":
            modules = Path(os.environ.get("CHECK_NODE_MODULES", "node_modules")).resolve(strict=True)
            (Path(directory) / "node_modules").symlink_to(modules, target_is_directory=True)
        return subprocess.call([sys.executable, "-IB", here / (target + ".py"), *args], cwd=directory,
                               env={**os.environ, "TMPDIR": directory, "XDG_CACHE_HOME": directory})


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))

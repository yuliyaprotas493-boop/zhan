"""Alternate two local source checkouts, using an independent Python process per sample."""
from pathlib import Path
import json
import os
import subprocess
import sys

root = Path(__file__).resolve().parents[3]
mode, other, rounds = sys.argv[1:]
old = Path(other).resolve(strict=True)
if mode == "project":
    base = "5d8362e07e6538003dbac1819f7b665111608032"
    code = """from measure_transactions import run
import json
print(json.dumps(run(16)))"""
elif mode == "seats":
    base = "212f765866a33229b12ddb694b0514a9d4132c67"
    code = """import runpy, sys, json, performance
from pathlib import Path
performance.__path__.insert(0, str(Path(sys.argv[1]) / 'backend/performance'))
driver = runpy.run_path(str(Path(sys.argv[1]) / 'scripts/benchmark-batch3-performance.py'))
print(json.dumps(driver['one'](sys.argv[2], Path.cwd())))"""
else:
    raise ValueError(mode)


def sha(tree):
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tree, text=True).strip()


if sha(old) != base:
    raise ValueError("incorrect baseline")
for i in range(int(rounds)):
    for tree in (old, root)[::1 if i % 2 == 0 else -1]:
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(str(tree/d) for d in ("backend", "docs/batch3")))
        args = [sys.executable, "-c", code, str(root), "wired" if tree == root else "integration"]
        row = json.loads(subprocess.check_output(args, cwd=tree, env=env))
        print(json.dumps(dict(sha=sha(tree), pair=i, **row)), flush=True)
        if mode == "seats" and row["accepted"] != 1:
            raise ValueError("fixture verification failed")

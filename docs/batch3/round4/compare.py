"""Run both wired versions in fresh processes, alternating the order of each pair."""
import json
import os
from pathlib import Path
import subprocess
import sys

old, new = [Path(arg).resolve(strict=True) for arg in sys.argv[1:]]
code = """
import runpy, json, subprocess
from pathlib import Path
row = runpy.run_path("scripts/benchmark-batch3-performance.py")["one"]("wired", Path.cwd())
print(json.dumps(dict(sha=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),**row)))
"""
for i in range(10):
    for tree in (new, old)[::1 if i % 2 == 0 else -1]:
        env = dict(os.environ, PYTHONPATH=str(tree / "backend"), STAGE_E_MODEL_ALLOW_PAID="0",
                   STAGE_E_MODEL_ROUTE_FILE="")
        row = json.loads(subprocess.check_output([sys.executable, "-c", code], cwd=tree, env=env))
        print(json.dumps(dict(pair=i, **row)), flush=True)
        if row["accepted"] != 1 or row["pending"]:
            raise RuntimeError("offline verification failed")

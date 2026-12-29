"""Alternate the pinned previous branch, current checkout and proposed finish in fresh interpreters."""
import json
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
baseline, proposed = (Path(arg).resolve(strict=True) for arg in sys.argv[1:])
if subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=baseline, text=True).strip() != (
        "212f765866a33229b12ddb694b0514a9d4132c67"):
    raise ValueError("expected pre-wiring baseline")
driver = root / "scripts/benchmark-batch3-performance.py"
code = """import json, runpy, sys
from pathlib import Path
import performance
performance.__path__.insert(0, str(Path(sys.argv[1]).parents[1]/"backend/performance"))
print(json.dumps(runpy.run_path(sys.argv[1])['one'](sys.argv[2], Path.cwd())))"""
trees = [("before", baseline), ("branch", root), ("proposal", proposed)]
for i in range(4):
    for label, tree in trees[::1 if i % 2 == 0 else -1]:
        mode = "integration" if label == "before" else "wired"
        row = json.loads(subprocess.check_output(
            [sys.executable, "-c", code, str(driver), mode], cwd=tree))
        row.update(tree=label, pair=i, extra_ms=row["with_audit_ms"]-row["ms"],
                   plan_excluding_worker_close_ms=row["stages_ms"]["_run_plan"]-sum(row["worker_close_ms"]))
        print(json.dumps(row), flush=True)
        if row["accepted"] != 1:
            raise SystemExit("evidence mismatch")

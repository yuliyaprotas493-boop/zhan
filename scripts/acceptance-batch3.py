#!/usr/bin/env python3
"""Repeatable CLI runner for the frozen Batch 3 independent acceptance suite.

Usage:
  python3 scripts/acceptance-batch3.py [--json-out path.json]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "backend") not in sys.path:
    sys.path.insert(0, str(REPO / "backend"))
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def env_snapshot() -> dict:
    git_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    git_branch = subprocess.check_output(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=REPO, text=True).strip()
    bwrap = shutil.which("bwrap")
    bwrap_ok = False
    if bwrap:
        bwrap_ok = subprocess.run([bwrap, "--ro-bind", "/", "/", "--unshare-net", "--", "/bin/true"], capture_output=True).returncode == 0
    return {"gitSha": git_sha, "gitBranch": git_branch, "bwrapPath": bwrap, "bwrapUnshareNetOk": bwrap_ok}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()

    info = env_snapshot()
    with tempfile.TemporaryDirectory(prefix="zhan-b3-run-") as td:
        os.environ["CONSOLE_DATA_DIR"] = td
        os.environ["GENAI_SPANS_DB"] = str(Path(td) / "ledger.sqlite3")
        os.environ["STAGE_E_MODEL_ROUTE_FILE"] = ""
        os.environ["STAGE_E_MODEL_ALLOW_PAID"] = "0"
        suite = unittest.TestLoader().loadTestsFromName("tests.batch3_acceptance.test_batch3_frozen")
        start = time.monotonic()
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        elapsed = round(time.monotonic() - start, 3)

    summary = {
        "env": info,
        "elapsedSec": elapsed,
        "testsRun": result.testsRun,
        "passed": result.testsRun - len(result.failures) - len(result.errors) - len(result.skipped),
        "failures": [{"test": str(t), "trace": tb} for t, tb in result.failures],
        "errors": [{"test": str(t), "trace": tb} for t, tb in result.errors],
        "skipped": [{"test": str(t), "reason": reason} for t, reason in result.skipped],
        "ok": result.wasSuccessful(),
    }
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps({k: summary[k] for k in ("elapsedSec", "testsRun", "passed", "ok")}, ensure_ascii=False))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())

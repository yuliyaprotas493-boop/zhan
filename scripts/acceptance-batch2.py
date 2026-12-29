#!/usr/bin/env python3
"""Repeatable CLI runner for the frozen Batch 2 independent holdout suite.

Usage:
  python3 scripts/acceptance-batch2.py [--json-out path.json]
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


def check_env() -> dict:
    git_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    git_branch = subprocess.check_output(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=REPO, text=True).strip()
    bins = {
        "console-core": (REPO / "backend/core-rust/target/release/console-core").exists(),
        "gen-runtime": (REPO / "backend/runtime-rust/target/release/gen-runtime").exists(),
        "genkernel": (REPO / "backend/genkernel-rust/target/release/genkernel").exists(),
    }
    bwrap_path = shutil.which("bwrap")
    bwrap_net_ok = False
    bwrap_err = None
    if bwrap_path:
        p = subprocess.run(
            [bwrap_path, "--ro-bind", "/", "/", "--unshare-net", "--", "/bin/true"],
            capture_output=True,
            text=True,
        )
        bwrap_net_ok = p.returncode == 0
        if not bwrap_net_ok:
            bwrap_err = (p.stderr or p.stdout).strip()
    else:
        bwrap_err = "bwrap not found in PATH"
    return {
        "gitSha": git_sha,
        "gitBranch": git_branch,
        "rustBins": bins,
        "bwrapPath": bwrap_path,
        "bwrapUnshareNetOk": bwrap_net_ok,
        "bwrapError": bwrap_err,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()

    env_info = check_env()
    with tempfile.TemporaryDirectory(prefix="zhan-b2-run-") as td:
        os.environ["CONSOLE_DATA_DIR"] = td
        os.environ["GENAI_SPANS_DB"] = str(Path(td) / "ledger.sqlite3")
        os.environ["STAGE_E_MODEL_ROUTE_FILE"] = ""
        os.environ["STAGE_E_MODEL_ALLOW_PAID"] = "0"

        loader = unittest.TestLoader()
        suite = loader.loadTestsFromName("tests.batch2_acceptance.test_holdout_suite")
        start = time.monotonic()
        runner = unittest.TextTestRunner(verbosity=2)
        result = runner.run(suite)
        elapsed = round(time.monotonic() - start, 3)

    summary = {
        "env": env_info,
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

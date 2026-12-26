"""Offline integration preflight. Construct trusted candidate ports in a disposable root only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from stage_e.batch2_host import SPEC, accepts, preflight


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract-only", action="store_true")
    args = parser.parse_args()
    expected = {(r, op) for r, port in SPEC["ports"].items() for op in port["operations"]}
    rows = SPEC["examples"]
    if len(rows) != len(expected) or {(x["role"], x["request"]["op"]) for x in rows} != expected:
        raise ValueError("incomplete sample coverage")
    if not all(accepts(x["role"], x["request"]) for x in rows):
        raise ValueError("invalid contract sample")
    report = {"version": SPEC["v"], "samples": len(rows), "liveDispatch": False}
    if not args.contract_only:
        report.update(preflight())
    print(json.dumps(report, sort_keys=True))
    return 2 if any(v != "constructed" for v in report.get("ports", {}).values()) else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Alternating, isolated Stage G benchmark. Use --suite smoke first."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from performance.measure import MODES, clock, frozen, hardware, sample


def cases(suite):
    if suite == "smoke":
        yield 16, 1024, 3, 2
    elif suite == "matrix":
        for n, size, few in [(256, 16384, 13), (16, 1024, 3)]:
            for dirty in (1, few, n):
                for rounds in (128, 16, 1):
                    yield n, size, rounds, dirty
    elif suite == "large":
        for rounds, dirty in [(128, 1), (16, 32), (1, 2048)]:
            yield 2048, 512, rounds, dirty
    elif suite == "reuse":
        yield 256, 16384, 128, 1
        yield 2048, 512, 128, 1
    elif suite == "delta":
        yield 2048, 512, 128, 1
        yield 256, 512, 4, 256
    elif suite == "capture":
        for rounds, dirty in [(128, 1), (16, 13)]:
            yield 256, 16384, rounds, dirty
    elif suite in ("exact", "clean"):
        yield 256, 16384, 128, 1


def run_child(case):
    # Same import and pinned reference setup in all four fresh processes.
    original = frozen(prior=case["suite"] == "reuse")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "candidate"
        root.mkdir()
        files = sorted(root / str(i) for i in range(case["files"]))
        result = sample(root, files, case["mode"], case["rounds"], case["dirty"],
                        case["size"], original, case["suite"] != "clean", case["suite"] in ("capture", "delta"),
                        case["suite"] in ("exact", "large", "delta", "reuse"))
    print(json.dumps(result))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--suite", default="smoke", choices=["smoke", "matrix", "large", "capture", "clean", "exact", "delta", "reuse"])
    p.add_argument("--pairs", type=int, default=5)
    p.add_argument("--child", help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.child:
        run_child(json.loads(args.child))
        return
    if args.pairs < 1:
        p.error("pairs must be positive")
    print(json.dumps({"hardware": hardware()}), flush=True)
    errors = 0
    for n, size, rounds, dirty in cases(args.suite):
        for pair in range(args.pairs):
            # Rotate and reverse to balance warmup and noisy neighbours.
            modes = ("journal", "delta") if args.suite == "delta" else MODES
            if args.suite == "reuse":
                modes = ("prior", "scandir")
            pivot = pair//2 % len(modes)
            order = modes[pivot:] + modes[:pivot]
            trace = None
            for pos, mode in enumerate(order[::-1] if pair % 2 else order):
                row = dict(suite=args.suite, files=n, size=size, rounds=rounds, dirty=dirty,
                           pair=pair, pos=pos, mode=mode)
                start = clock()
                try:
                    proc = subprocess.run([sys.executable, __file__, "--child", json.dumps(row)],
                                          text=True, capture_output=True, timeout=240)
                    row["process_ms"] = (clock()-start)/1e6
                    if proc.returncode:
                        raise RuntimeError(f"{proc.returncode}: {proc.stderr}")
                    row.update(json.loads(proc.stdout))
                    if trace is not None and trace != row["trace"]:
                        raise ValueError("different checkpoint trace")
                    trace = row["trace"]
                except Exception:
                    row.update(error=traceback.format_exc(), accepted=0)
                    errors += 1
                print(json.dumps(row, separators=(",", ":")), flush=True)
    sys.exit(bool(errors))


if __name__ == "__main__":
    main()

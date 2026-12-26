#!/usr/bin/env python3
"""Alternate fresh child processes. Patches only affect these synthetic fixtures."""
import argparse
from contextlib import ExitStack
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import resource
import runpy
import sqlite3
import subprocess
import sys
import traceback
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from performance import host_walk, artifact_walk
from performance.fd_pair import fd_pair
from performance.indent_store import StateJson
from performance.measure import hardware, clock
from stage_e.evidence_progress import candidate_revision
from stage_g.artifacts import tree_hashes
from stage_g import org_runner
from miniswe_adapter import host_acceptance as host

REFERENCE = "03a555c866df2d79103f3ae130e3667b634f5ae6"
MODES = {"legacy": (), "prior": (), "fd": ("fd",), "range": ("range",),
         "host": ("host",), "review": ("review",), "native": ("native",),
         "walks": ("host", "review"), "formatted": ("host", "review", "native"),
         "python": ("fd", "host", "review"),
         "duo": ("fd", "host", "review", "native", "duo"),
         "quad": ("fd", "host", "review", "native", "quad"),
         "full": ("fd", "host", "review", "native")}
PROOFS = {True: "3bd344ed29b586f6294d6446924285575309f4c53bf495e39d080fc96ca8c7f3",
          False: "af2f8594702c1f984827949d338497f5c8fea336e1e9f63350950ea8bebccf97"}


def after(root):
    """Uncached reference functions and persistent records, outside run_org."""
    org = json.loads((root/"org.json").read_text())
    accepted, = org["acceptance"]
    base, candidate = root/"base", root/"candidate"
    gate = host.size_and_safety_gate(base, candidate, org_runner.REPO/"docs/size-ratchet.json")
    revision = candidate_revision(candidate)
    if (not org["passed"] or not org["reviewPassed"] or not accepted["passed"]
            or accepted["sizeAndSafetyGate"] != gate or not gate["passed"]
            or revision != org["candidateRevision"] or revision != accepted["candidateRevision"]
            or not accepted["revisionStableDuringAcceptance"] or not accepted["functionalPassed"]):
        raise ValueError("host reference mismatch")
    original = hashlib.sha256(b"0"*16384).hexdigest()
    expected = {str(i): original for i in range(256)}
    if tree_hashes(base) != expected:
        raise ValueError("incorrect base bytes")
    for i in range(1, 7):
        expected[str(i)] = hashlib.sha256(f"result {i}\n".encode()).hexdigest()
    if tree_hashes(candidate) != expected:
        raise ValueError("incorrect candidate bytes")
    directory = root/"genorg-state"
    raw = (directory/"organization-state.json").read_bytes()
    state = json.loads(raw)
    events = [json.loads(line) for line in (directory/"organization-events.jsonl").read_bytes().splitlines()]
    if (json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True).encode() != raw
            or state["revision"] != 16 or len(state["stations"]) != 6
            or not all(v["state"] == "done" for v in state["stations"].values())
            or [e["seq"] for e in events] != list(range(1, state["seq"]+1)) or not events):
        raise ValueError("state or events not durable")
    return len(events)


def observe_copy(copy, metrics):
    """Separate diagnostics only. Measure resource use of both copies together."""
    def usage():
        r = resource.getrusage(resource.RUSAGE_SELF)
        io = {k: int(v) for k, v in (line.split(":") for line in Path("/proc/self/io").read_text().splitlines())}
        return dict(user_ms=r.ru_utime*1000, sys_ms=r.ru_stime*1000,
                    voluntary=r.ru_nvcsw, involuntary=r.ru_nivcsw,
                    write_bytes=io["write_bytes"], wchar=io["wchar"], read_bytes=io["read_bytes"])

    def measured(*args, **kwargs):
        start = usage()
        result = copy(*args, **kwargs)
        metrics["writer"] = {k: v-start[k] for k, v in usage().items()}
        return result
    return measured


def run(mode, nested, detail, library, diagnose=False):
    app = runpy.run_path(str(Path(__file__).with_name("benchmark-batch2-e-io.py")))
    features = MODES[mode]
    metrics = dict(direct_reads=0, direct_bytes=0)
    fmt = StateJson(library) if "native" in features else None
    original_io = Path.read_bytes, os.stat, os.scandir, host._files

    def extra(shared, workers):
        app["independent"](shared, workers)
        t = clock()
        # Keep the extra independent reread separate from the timed call counters.
        with patch.object(Path, "read_bytes", original_io[0]), patch("os.stat", original_io[1]), \
                patch("os.scandir", original_io[2]), patch.object(host, "_files", original_io[3]):
            metrics["events"] = after(Path(shared.control.run_dir).parent)
        metrics["reference_ms"] = (clock()-t)/1e6

    def reader(fn, hashed):
        def count(path):
            result = fn(path)
            metrics["direct_reads"] += 1
            metrics["direct_bytes"] += result[1] if hashed else len(result)
            return result
        return count

    with ExitStack() as stack:
        bindings = dict(independent=extra)
        if "fd" in features or "range" in features:
            workers = 2 if "duo" in features else 4 if "quad" in features else 1
            bindings["copy_pair"] = partial(fd_pair, mode="range" if "range" in features else "stream",
                                            workers=workers)
        if diagnose:
            if mode == "legacy":
                raise ValueError("writer diagnostics require paired copies")
            bindings["copy_pair"] = observe_copy(bindings.get("copy_pair", app["copy_pair"]), metrics)
        if fmt:
            stack.enter_context(patch("genorg.org_base.json", fmt))
        if "review" in features:
            stack.enter_context(patch("stage_g.scan.tree_hashes", artifact_walk.hashes))
            stack.enter_context(patch.object(artifact_walk, "_read", reader(artifact_walk._read, False)))
        if "host" in features:
            stack.enter_context(patch.object(host, "_files", host_walk.inventory))
            stack.enter_context(patch.object(host, "candidate_revision", host_walk.revision))
            stack.enter_context(patch.object(host_walk, "_hash_file", reader(host_walk._hash_file, True)))
        previous = app["run"]
        stack.enter_context(patch.dict(previous.__globals__, **bindings))
        result = previous("legacy" if mode == "legacy" else "both", nested, detail)
    result.update(metrics, native_count=fmt.encoded if fmt else 0, fallbacks=fmt.fallbacks if fmt else 0)
    result["total_reads"] = result["reads"]+metrics["direct_reads"]
    result["total_bytes"] = result["bytes"]+metrics["direct_bytes"]
    if (result["proof"] != PROOFS[nested] or result["saves"] != 16 or result["syncs"] != 31
            or result["total_reads"] != 3103 or result["total_bytes"] != 49548661
            or (fmt and fmt.encoded != 16) or result["pending"]):
        result.update(accepted=0, error="different workload, storage or evidence")
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--modes", nargs="+", choices=MODES, default=["prior", "python", "full"])
    p.add_argument("--pairs", type=int, default=8)
    p.add_argument("--shared", action="store_true")
    p.add_argument("--phases", action="store_true")
    p.add_argument("--diagnose", action="store_true")
    p.add_argument("--resident", action="store_true")
    p.add_argument("--child", choices=MODES)
    p.add_argument("--library", type=Path)
    args = p.parse_args()
    if args.child:
        print(json.dumps(run(args.child, not args.shared, args.phases, args.library, args.diagnose)))
        return
    if args.resident and "legacy" in args.modes:
        p.error("resident diagnostics use only paired writers")
    if args.pairs < 1 or len(set(args.modes)) != len(args.modes):
        p.error("positive count and unique modes required")
    print(json.dumps(dict(hardware=hardware(), reference=REFERENCE, sqlite=sqlite3.sqlite_version,
                          nested=not args.shared, phases=args.phases, modes=args.modes,
                          pairs=args.pairs, diagnose=args.diagnose, resident=args.resident)), flush=True)
    errors = 0
    for k in range(args.pairs):
        pivot = k//2 % len(args.modes)
        order = args.modes[pivot:] + args.modes[:pivot]
        for pos, mode in enumerate(reversed(order) if k % 2 else order):
            row = dict(pair=k, pos=pos, mode=mode)
            try:
                cmd = [sys.executable, __file__, "--child", mode]
                if args.shared:
                    cmd.append("--shared")
                if args.phases:
                    cmd.append("--phases")
                if args.diagnose:
                    cmd.append("--diagnose")
                if args.library:
                    cmd.extend(["--library", str(args.library)])
                start = clock()
                if args.resident:
                    row.update(run(mode, not args.shared, args.phases, args.library, args.diagnose))
                    row["resident_ms"] = (clock()-start)/1e6
                else:
                    child = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
                    row["process_ms"] = (clock()-start)/1e6
                    if child.returncode:
                        raise RuntimeError(child.stderr)
                    row.update(json.loads(child.stdout))
            except Exception:
                row.update(accepted=0, error=traceback.format_exc())
            errors += 1-row["accepted"]
            print(json.dumps(row, separators=(",", ":")), flush=True)
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())

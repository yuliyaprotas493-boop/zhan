#!/usr/bin/env python3
"""Compare sorted fixture diffs. Include Python encoding, IPC and child teardown."""
import argparse
import hashlib
import json
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import time
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from performance.measure import clock, hardware, mem, summary
from stage_g.artifacts import diff_trees


def fixture(n, dirty, rounds):
    base = {f"f{i:05}": hashlib.sha256(str(i).encode()).hexdigest() for i in range(n)}
    cases = []
    for k in range(rounds):
        new = base.copy()
        for j in range(dirty):
            name = f"f{(k*dirty+j)%n:05}"
            new[name] = hashlib.sha256(f"v{k}-{j}".encode()).hexdigest()
        if k % 4 == 3:
            del new["f00000"]
            new["other"] = base["f00000"]
        cases.append((base, new))
    return cases


def encode(pair):
    return ("\t".join(" ".join(f"{k}={v}" for k, v in d.items()) for d in pair)+"\n").encode()


def children():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return (r.ru_utime+r.ru_stime)*1000, r.ru_maxrss


def run(binary, mode, pairs, expected):
    cpu0, _ = children()
    cpu = time.process_time_ns()
    start = clock()
    encoded_ms, kernel_ms, wire = 0, [], []
    tx = rx = 0
    if mode == "python":
        results = [diff_trees(*p) for p in pairs]
    else:
        responses = []
        args = [binary] + (["ack"] if mode == "ack" else [])
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE) if mode in (
            "resident", "ack") else None
        try:
            batch = []
            for p in pairs:
                t = clock()
                data = encode(p)
                encoded_ms += (clock()-t)/1e6
                tx += len(data)
                t = clock()
                if proc:
                    proc.stdin.write(data)
                    proc.stdin.flush()
                    responses.append(proc.stdout.readline())
                elif mode == "launch":
                    responses.append(subprocess.check_output(args, input=data))
                else:
                    batch.append(data)
                    continue
                wire.append((clock()-t)/1e6)
            if mode == "batch":
                t = clock()
                responses = subprocess.check_output(args, input=b"".join(batch)).splitlines(keepends=True)
                wire.append((clock()-t)/1e6)
        finally:
            if proc:
                proc.stdin.close()
                proc.stdout.close()
                if proc.wait(timeout=5):
                    raise RuntimeError("Rust worker exited with error")
        results = []
        for response in responses:
            rx += len(response)
            ns, answer = response.decode().rstrip("\n").split("\t", 1)
            kernel_ms.append(int(ns)/1e6)
            if mode != "ack":
                results.append(dict(zip(("added", "modified", "deleted"),
                                        [s.split() for s in answer.split("\t")], strict=True)))
    wall = (clock()-start)/1e6
    own = (time.process_time_ns()-cpu)/1e6
    child, peak = children()
    if mode != "ack" and results != expected:
        raise ValueError("Rust and Python diffs disagree")
    if mode == "ack" and len(kernel_ms) != len(pairs):
        raise ValueError("lost acknowledgement")
    return dict(ms=wall, cpu_ms=own+child-cpu0, rss_kib=mem(), child_peak_to_date_kib=peak,
                tx=tx, rx=rx, encode_ms=encoded_ms, kernel_ms=sum(kernel_ms),
                transport_ms=summary(wire), accepted=len(results))


def high_water(binary, cases, expected):
    """Separate live-process reading. RUSAGE_CHILDREN also includes rustc."""
    with subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        for pair, reference in zip(cases, expected, strict=True):
            proc.stdin.write(encode(pair))
            proc.stdin.flush()
            fields = proc.stdout.readline().decode().rstrip("\n").split("\t")[1:]
            if [x.split() for x in fields] != list(reference.values()):
                raise ValueError("resident output mismatch")
        status = Path(f"/proc/{proc.pid}/status").read_text()
        proc.stdin.close()
        if proc.wait(timeout=5):
            raise RuntimeError("nonzero exit")
    return int(next(line.split()[1] for line in status.splitlines() if line.startswith("VmHWM:")))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pairs", type=int, default=5)
    parser.add_argument("--memory-only", action="store_true")
    args = parser.parse_args()
    print(json.dumps(dict(hardware=hardware())), flush=True)
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "diff"
        subprocess.run(["rustc", "--edition=2021", "-C", "overflow-checks=yes", "-O",
                        Path(__file__).resolve().parents[1] / "backend/performance/diff_probe.rs",
                        "-o", binary], check=True)
        modes = ["python", "launch", "resident", "batch", "ack"]
        for n, dirty in [(256, 1), (2048, 32), (2048, 2048)]:
            cases = fixture(n, dirty, 32)
            expected = [diff_trees(*p) for p in cases]
            if args.memory_only:
                print(json.dumps(dict(files=n, dirty=dirty, rust_peak_kib=high_water(binary, cases, expected))))
                continue
            for k in range(args.pairs):
                for mode in modes[::(-1 if k % 2 else 1)]:
                    row = dict(files=n, dirty=dirty, rounds=len(cases), pair=k, mode=mode)
                    try:
                        row.update(run(binary, mode, cases, expected))
                    except Exception:
                        row.update(error=traceback.format_exc(), accepted=0)
                        failures += 1
                    print(json.dumps(row), flush=True)
    sys.exit(bool(failures))


if __name__ == "__main__":
    main()

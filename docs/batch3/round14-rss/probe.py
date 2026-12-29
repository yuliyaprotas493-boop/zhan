"""Measure what a short-lived, sandboxed Python module can independently report."""
from concurrent.futures import ThreadPoolExecutor
import ctypes
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

MODULE = """import sys, json, os, resource
data = json.load(sys.stdin)
buf = bytearray(data["mib"] << 20)
del buf
print(json.dumps({"pid":os.getpid(),"self":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}))
"""


def probe(binary, mib):
    with TemporaryDirectory() as temp:
        root = Path(temp)
        ws = root / "input"
        ws.mkdir()
        (ws / "mod.py").write_text(MODULE)
        cap = "mod.check"
        reg = root / "registry.json"
        binding = dict(kind="module", interpreter="python3", path="mod.py")
        reg.write_text(json.dumps(dict(capabilities=[dict(id=cap,tier="module",binding=binding,effect="exec")])))
        req = dict(invocationId="sample",capabilityId=cap,input=dict(mib=mib),
                   grant=dict(capabilities=[cap],workspace=str(ws),maxEffect="exec",allowNetwork=False))
        cmd = [binary,"invoke","--stdin","--state-dir",str(root/"state"),"--registry",str(reg)]
        p = subprocess.run(cmd,input=json.dumps(req).encode(),capture_output=True,timeout=10,check=True)
        r = json.loads(p.stdout)
        assert r["status"] == "succeeded" and r["sandbox"] == "bwrap"
        assert r["output"]["pid"] == 2 and r["exitCode"] == 0
        return [mib, r["output"]["self"], r["peakTreeRssKb"], r["processDurationMs"]]


def usage():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return round((r.ru_utime+r.ru_stime)*1e6)


def collect(before, after):
    # Keep the test driver's own orphaned bwrap init processes from accumulating
    # on a container host whose PID 1 does not reap. No production state change.
    libc = ctypes.CDLL(None, use_errno=True)
    assert libc.prctl(36, 1, 0, 0, 0) == 0  # Linux PR_SET_CHILD_SUBREAPER
    results = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for label in ("before", "after", "after", "before"):
            binary = before if label == "before" else after
            cpu = usage()
            start = time.monotonic_ns()
            rows = list(pool.map(lambda x:probe(binary,x), [0,0,0,16]*12))
            while True:
                try:
                    os.wait()
                except ChildProcessError:
                    break
            results.append(dict(build=label,cpuUs=usage()-cpu,elapsedNs=time.monotonic_ns()-start,rows=rows))
    return results


def summary(path):
    trials = [json.loads(line) for line in path.read_text().splitlines()]
    assert [t["build"] for t in trials] == ["before","after","after","before"]
    for build in ("before","after"):
        batches = [t for t in trials if t["build"] == build]
        rows = [r for b in batches for r in b["rows"]]
        assert [r[0] for r in rows] == [0,0,0,16]*24
        print(path.name,build,"CPU s",sum(b["cpuUs"] for b in batches)/1e6,
              "wall s",sum(b["elapsedNs"] for b in batches)/1e9)
        for mib in (0,16):
            group = [(own,tree) for size,own,tree,_ in rows if size == mib]
            print("MiB",mib,"cases",len(group),"<=1000",sum(tree<=1000 for own,tree in group),
                  "below self",sum(tree<own for own,tree in group))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    if len(sys.argv) == 1:
        for name in ("debug","release"):
            summary(Path(__file__).with_name(name+".jsonl"))
    else:
        for run in collect(*sys.argv[1:]):
            print(json.dumps(run))

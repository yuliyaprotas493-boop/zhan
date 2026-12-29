"""Independent CLI observations, replay check and interval counterexamples."""
import argparse
from copy import deepcopy
from hashlib import sha256
import itertools
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic_ns, time_ns

from project import scope
from compare import coverage, validate


def cli(binary,root):
    area = root / "input"
    area.mkdir()
    source = area / "sample"
    source.write_bytes(b"test data" * 500000)
    source.chmod(0o400)
    digest = sha256(source.read_bytes()).hexdigest()

    def invoke(iid,*extra):
        command = [str(binary),"invoke","--stdin","--state-dir",str(root/"state"),*extra]
        body = dict(invocationId=iid,capabilityId="fn.sha256",input=dict(path="sample"),
                    grant=dict(capabilities=["fn.sha256"],workspace=str(area),allowNetwork=False))
        begin = monotonic_ns()
        wall = time_ns()//10**6
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            out,_ = proc.communicate(json.dumps(body).encode(),timeout=10)
        return json.loads(out),proc.pid,begin,monotonic_ns(),wall,time_ns()//10**6

    before,*_ = invoke("hold","--max-concurrent","0")
    assert before["status"] == "resource_rejected" and "builtinTiming" not in before
    original,pid,a,b,w1,w2 = invoke("first")
    assert original["status"] == "succeeded" and original["output"] == digest
    assert w1 <= original["finishedAtMs"] <= w2
    span = original["builtinTiming"]
    assert span["runtimePid"] == pid and span["scope"] == scope()
    assert a <= int(span["receivedNs"]) <= int(span["startedNs"]) < int(span["endedNs"]) <= int(span["finishedNs"]) <= b
    raw = root/"state/receipts/first.json"
    stored = raw.read_bytes()
    assert original == json.loads(stored)
    replay,other,*_ = invoke("first")
    assert pid != other and replay.pop("replayed") is True
    assert replay == original and raw.read_bytes() == stored
    new,*_ = invoke("second")
    assert new["output"] == digest and int(new["builtinTiming"]["startedNs"]) > b
    print("PASS CLI admission, PID, clock, outer bounds, disk, replay, sequential calls")


def check(raw):
    intervals = list(itertools.combinations(range(6),2))
    trials = 0
    for spans in itertools.combinations_with_replacement(intervals,3):
        expected = {}
        for t in range(5):
            k = sum(a <= t < b for a,b in spans)
            if k:
                expected[k] = expected.get(k,0) + 1
        assert expected == coverage(spans)
        trials += 1
    print(f"PASS {trials} integer interval combinations")
    records = list(map(json.loads, raw.read_text().splitlines()[1:]))
    validate(records)
    for case in ("clock","scope","samePid","missing","inverted","outside","rounded"):
        copy = deepcopy(records)
        p = copy[0]
        values = iter(p["spans"].values())
        span = next(values)
        if case in ("clock","scope"):
            p[case] = "unknown"
        elif case == "samePid":
            span[0] = next(values)[0]
        elif case == "missing":
            p["spans"].popitem()
        elif case == "inverted":
            span[2],span[3] = span[3],span[2]
        elif case == "outside":
            span[1] = "1"
        else:
            span[2] = float(span[2])
        try:
            validate(copy)
        except AssertionError:
            continue
        raise ValueError("accepted " + case)
    print("PASS 7 invalid time projections rejected")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions are required")
    parser = argparse.ArgumentParser()
    parser.add_argument("raw", type=Path)
    parser.add_argument("--runtime", type=Path)
    args = parser.parse_args()
    if args.runtime:
        with TemporaryDirectory() as temp:
            cli(args.runtime.resolve(),Path(temp).resolve())
    check(args.raw)

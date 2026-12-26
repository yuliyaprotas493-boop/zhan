"""Measure exact-read scratch pairs, then independently verify the complete pair."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from performance.pack import capture, materialize
from performance.incremental import project


def sample(root, base, expected, count):
    start = perf_counter_ns()
    view = project(base, base.key, reads=list(expected)[:count])
    left, right = root/"left", root/"right"
    materialize(view, view.key, left, right)
    built = perf_counter_ns()
    for tree in (left, right):
        if {p.name: p.read_bytes() for p in tree.iterdir()} != dict(list(expected.items())[:count]):
            raise ValueError("projection contents")
    checked = perf_counter_ns()
    changed = {"0": (left/"0").read_bytes() + b"!"}
    final = project(base, base.key, writes=["0"], changes=changed)
    a, b = root/"a", root/"b"
    materialize(final, final.key, a, b)
    ready = perf_counter_ns()
    for tree in (a, b):
        if {p.name: p.read_bytes() for p in tree.iterdir()} != expected | changed:
            raise ValueError("final contents")
    end = perf_counter_ns()
    return dict(count=count, scratch_ms=(built-start)/1e6, check_ms=(checked-built)/1e6,
                final_ms=(ready-checked)/1e6, audit_ms=(end-ready)/1e6, total_ms=(end-start)/1e6)


with TemporaryDirectory() as tmp:
    src = Path(tmp)
    expected = {str(i): i.to_bytes(4, "little") * 1024 for i in range(1024)}
    for rel, data in expected.items():
        (src/rel).write_bytes(data)
    start = perf_counter_ns()
    base = capture(src, lambda *_: ())
    print(json.dumps(dict(capture_ms=(perf_counter_ns()-start)/1e6)), flush=True)
    for i in range(6):
        for count in ([8, 1024] if i % 2 == 0 else [1024, 8]):
            with TemporaryDirectory() as path:
                print(json.dumps(dict(pair=i, **sample(Path(path), base, expected, count))), flush=True)

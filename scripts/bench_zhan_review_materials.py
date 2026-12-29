"""Time only the two material trees checked by review_trial._tested. No model or live project."""
import argparse
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import median
from subprocess import check_output
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from stage_e.work_site import materials
from verification.review_sources import digest, encode


def frozen():
    # A pinned public input, independent of the running implementation.
    base = "f2b2b03e5c0493195a7198929e069bdb9d0665dd"
    folder = "src/stage-e-genui/v9"
    paths = check_output(["git", "ls-tree", "-r", "--name-only", base, "--", folder]).decode().splitlines()
    assert len(paths) == 55
    return {p: check_output(["git", "show", base + ":" + p]) for p in paths}


@contextmanager
def reads(paths):
    """Count successful payload reads by file identity, excluding the seal. Run outside timings."""
    targets = {(i.st_dev, i.st_ino) for i in (path.stat() for path in paths)}
    assert len(targets) == len(paths)
    counts = Counter()
    fdopen = os.fdopen

    @contextmanager
    def observe(fd, *args, **kwargs):
        with fdopen(fd, *args, **kwargs) as stream:
            info = os.fstat(fd)
            key = (info.st_dev, info.st_ino)
            if key in targets:
                original = stream.read

                def record(*a, **kw):
                    data = original(*a, **kw)
                    assert len(data) == info.st_size
                    counts[key] += 1
                    return data
                stream.read = record
            yield stream

    with patch.object(os, "fdopen", observe):
        yield counts
    assert counts.keys() == targets


def measure(home, files, rounds):
    data = home / ".local" / "project"
    source = data / "samples"
    tested = home / "tested"
    changed = dict(files)
    for path in sorted(files)[:3]:
        changed[path] += b"\n"
    inventory = {k: sha256(v).hexdigest() for k, v in files.items()}
    expected = {k: sha256(v).hexdigest() for k, v in changed.items()}
    paths = []
    for directory, entries in [(source, files), (tested, changed)]:
        for key, value in entries.items():
            p = directory / key
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(value)
            paths.append(p)
    (data / "project.json").write_bytes(encode(dict(sources=digest(inventory))))

    def both():
        assert materials(tested, expected) == changed
        assert materials(source, inventory, sealed=True) == files

    with reads(paths) as counts:
        both()
    both()
    elapsed, cpu = [], []
    for _ in range(rounds):
        t, p = perf_counter_ns(), process_time_ns()
        both()
        cpu.append(process_time_ns() - p)
        elapsed.append(perf_counter_ns() - t)
    return dict(filesPerTree=len(files), baselineBytes=sum(map(len, files.values())),
                inputDigest=digest(inventory), testedDigest=digest(expected),
                payloadReads=sum(counts.values()), readsPerFile=dict(Counter(counts.values())),
                elapsedNs=elapsed, cpuNs=cpu, medianMs=dict(wall=median(elapsed)/1e6, cpu=median(cpu)/1e6))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=21)
    parser.add_argument("--descending", action="store_true")
    args = parser.parse_args()
    if not __debug__ or not 1 <= args.rounds <= 1000:
        raise SystemExit("Assertions and 1–1000 rounds required")
    os.umask(0o077)
    v9 = frozen()
    large = dict(v9)
    for i in range(44):
        large[f"more/f{i}.txt"] = b"x" * 79000
    assert sum(map(len, large.values())) + 3 <= 4 * 1024 * 1024
    cases = [{"a.txt": b"one\n"}, v9, large]
    for case in reversed(cases) if args.descending else cases:
        with TemporaryDirectory() as tmp:
            print(json.dumps(measure(Path(tmp), case, args.rounds), sort_keys=True), flush=True)

"""Backend for the offline benchmark. No production imports this module."""
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import resource
import statistics
import subprocess
import sys
import time
from contextlib import nullcontext
from unittest.mock import patch

from stage_g.scan import CandidateScans
from .journal import JournalScans

BASE = os.environ.get("BATCH2_E_BASE", "0f057e5533f7ca0a09e28d92e3fa2f5d429059e6")
REPO = Path(__file__).resolve().parents[2]
MODES = ("full", "batch1", "scandir", "journal")
clock = time.perf_counter_ns


def frozen(*, prior=False):
    ref = BASE
    checksum = "aea63c54fd141a2084772a3f843815d1c2f7008e621018fcf95b7c404396ff3a"
    if prior:
        # The override also works after git am changes the original commit ID.
        ref = os.environ.get("BATCH2_E_PRIOR", "9ed21288154fc8b017c21b5661875c50bca9f8d5")
        checksum = "fa51aa02ad67cf1e5eac76fc4a4b561db22b872ec585c7c6eab9490e90a7a713"
    source = subprocess.check_output(["git", "show", ref + ":backend/stage_g/scan.py"], cwd=REPO)
    if hashlib.sha256(source).hexdigest() != checksum:
        raise ValueError("unexpected baseline")
    namespace = {"__package__": "stage_g"}
    exec(compile(source, "batch1/scan.py", "exec"), namespace)
    return namespace["CandidateScans"]


def summary(samples):
    data = sorted(samples)
    if not data:
        return None
    return dict(n=len(data), p50=round(statistics.median(data), 6),
                p95=round(data[math.ceil(len(data)*.95)-1], 6), max=round(max(data), 6))


def mem():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def disk():
    return int(next(line.split()[1] for line in Path("/proc/self/io").read_text().splitlines()
                    if line.startswith("read_bytes:")))


def cgroup_value(name):
    """Missing cgroup v2 files are unknown, never unlimited or zero."""
    try:
        value = (Path("/sys/fs/cgroup") / name).read_text().strip()
    except (OSError, UnicodeError):
        return None
    return value or None


def hardware():
    return dict(kernel=platform.release(), python=sys.version, cpu=next(
        line.split(":")[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
        if line.startswith("model name")), affinity=sorted(os.sched_getaffinity(0)),
        quota=cgroup_value("cpu.max"), memory=cgroup_value("memory.max"),
        fs=subprocess.check_output(["stat", "-f", "-c", "%T", "."], text=True).strip(),
        rust=subprocess.check_output(["rustc", "--version"], text=True).strip(), base=BASE)


class Counts:
    """Count explicit Python calls, not implicit fstat inside open or physical I/O."""
    def __init__(self):
        self.stats = self.dirs = self.reads = self.bytes = 0

    def instrument(self):
        read, query, scandir = Path.read_bytes, os.stat, os.scandir

        def content(path):
            data = read(path)
            self.reads += 1
            self.bytes += len(data)
            return data

        def metadata(*args, **kwargs):
            self.stats += 1
            return query(*args, **kwargs)

        def listing(*args, **kwargs):
            self.dirs += 1
            return scandir(*args, **kwargs)

        return (patch.object(Path, "read_bytes", content), patch.object(os, "stat", metadata),
                patch.object(os, "scandir", listing))


def check(files, rounds, dirty, size, history, initial_byte):
    """Independent content model. Check every key, value, and iteration order."""
    initial = hashlib.sha256(initial_byte*size).hexdigest()
    expected = dict.fromkeys((p.name for p in files), initial)
    trace = hashlib.sha256()
    for i, actual in enumerate(history):
        if i % 2:
            k = i // 2
            digest = hashlib.sha256(bytes([k % 211 + 1])*size).hexdigest()
            for j in range(dirty):
                expected[files[(k*dirty + j) % len(files)].name] = digest
        if actual != expected or list(actual) != list(expected):
            raise ValueError(f"checkpoint {i} differs from independently generated manifest")
        trace.update(json.dumps(actual, separators=(",", ":")).encode())
    if len(history) != 2*rounds+1:
        raise ValueError("missing checkpoint")
    return trace.hexdigest()


def sample(root, files, mode, rounds, dirty, size, original, count=True, capture=False, exact=False):
    initial_byte = b"\x00" if exact else b"0"
    for f in files:
        f.write_bytes(initial_byte*size)
    history, before, after, writes = [], [], [], []
    counts = Counts()
    hooks = counts.instrument() if count else [nullcontext() for _ in range(3)]
    from stage_g.artifacts import ArtifactStore, diff_trees
    store = ArtifactStore(root.parent / "output") if capture else None
    diffs, records = [], []
    physical = disk()
    with hooks[0], hooks[1], hooks[2]:
        cpu = time.process_time_ns()
        start = clock()
        if mode in ("journal", "delta"):
            session = JournalScans(root)
        else:
            cls = original if mode != "scandir" else CandidateScans
            session = nullcontext(cls(root, controlled=mode != "full"))
        with session as scans:
            for i in range(rounds):
                t = clock()
                history.append(scans.snapshot())
                before.append(clock()-t)
                t = clock()
                for j in range(dirty):
                    path = files[(i*dirty+j) % len(files)]
                    if mode in ("journal", "delta"):
                        with scans.writing(path.name):
                            path.write_bytes(bytes([i % 211 + 1])*size)
                    else:
                        path.write_bytes(bytes([i % 211 + 1])*size)
                writes.append(clock()-t)
                t = clock()
                if mode == "delta":
                    current, changes = scans.snapshot_diff()
                    history.append(current)
                else:
                    history.append(scans.snapshot())
                after.append(clock()-t)
                if capture:
                    if mode != "delta":
                        changes = diff_trees(*history[-2:])
                    diffs.append(changes)
                    records.extend(store.capture_changes(root, changes, seat_id=str(i)))
            t = clock()
            history.append(scans.verify())
            if capture and not store.verify()["ok"]:
                raise ValueError("invalid artifact bytes")
        end = clock()
        cpu = time.process_time_ns()-cpu
    metrics = dict(ms=(end-start)/1e6, cpu_ms=cpu/1e6, rss_kib=mem(), disk_bytes=disk()-physical,
                   initial_ms=before[0]/1e6, verify_ms=(end-t)/1e6, writes_ms=sum(writes)/1e6,
                   before_us=summary([x/1000 for x in before[1:]]),
                   after_us=summary([x/1000 for x in after]),
                   checkpoints_ms=(sum(before)+sum(after))/1e6,
                   fallback=getattr(scans, "fallback", None),
                   fallback_scans=getattr(scans, "full_scans", 0))
    if count:
        metrics.update(vars(counts))
    metrics["trace"] = check(files, rounds, dirty, size, history, initial_byte)
    if capture:
        expected = []
        for i, diff in enumerate(diffs):
            before, after = history[i*2:i*2+2]
            # Both snapshots already passed the independent content model.
            names = sorted(k for k in after if after[k] != before[k])
            if diff != {"added": [], "deleted": [], "modified": names}:
                raise ValueError("wrong changes")
            expected.extend((str(i), k, after[k]) for k in names)
        actual = [(r["producerSeat"], r["name"], r["sha256"]) for r in records]
        if actual != expected or store.list() != records:
            raise ValueError("wrong artifact index or attribution")
        metrics["artifacts"] = len(actual)
    if exact:
        for i in range(rounds):
            before, after = history[i*2:i*2+2]
            if sum(after[k] != before[k] for k in after) != dirty:
                raise ValueError("expected a content change for every write")
    metrics["accepted"] = len(history)
    return metrics

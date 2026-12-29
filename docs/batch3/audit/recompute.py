"""Independently check recorded, offline runs. Run from any directory with python3."""
import json
from pathlib import Path
from statistics import median, mean

ROOT = Path(__file__).resolve().parents[3]
PERF = ROOT / "backend/performance/evidence/round2"
CORE = ROOT / "docs/batch3/round3"


def read(folder, name, n):
    data = [json.loads(line) for line in (folder / (name + ".jsonl")).read_text().splitlines()]
    assert len(data) == n, name
    return data


def groups(data, field, values, n):
    assert len(data) == len(values) * n
    for value in values:
        rows = [x for x in data if x[field] == value]
        assert sorted(x["pair"] for x in rows) == list(range(n))
        yield value, rows


def med(rows, *keys):
    return [round(median(r[k] for r in rows), 3) for k in keys]


def performance():
    for name in ("chain", "construction"):
        data = read(PERF, name, 12)
        assert len({r["proof"] for r in data}) == 1
        for r in data:
            assert (r["status"], r["accepted"], r["pending"], r["settled"], r["spent"]) == ("accepted", 1, 0, 8, 960)
            assert len(r["stops"]) == 7 and abs(sum(r["stops"]) - r["stop_ms"]) < 1e-5
        for tree, rows in groups(data, "tree", ["before", "branch", "proposal"], 4):
            keys = ["ms", "stop_ms", "with_audit_ms"]
            if name == "construction":
                keys += ["construction_ms", "file_write_ms", "extra_ms"]
            print(name, tree, dict(zip(keys, med(rows, *keys))))
    data = read(PERF, "width", 19)[1:]
    for width, rows in groups(data, "width", [1, 4, 8, 16, 32, 64], 3):
        for r in rows:
            assert r["verified"] == len(r["tasks"]) == len({t["key"] for t in r["tasks"]}) == 128
        print("width", width, "ms, upstream_peak", med(rows, "ms", "upstream_peak"))
    data = read(PERF, "projection", 13)
    print(data[0])
    for count, rows in groups(data[1:], "count", [8, 1024], 6):
        print("projection", count, "scratch_ms, total_ms", med(rows, "scratch_ms", "total_ms"))
    for name in ("bytes", "storage"):
        data = read(PERF, name, 139)[1:]
        assert all(r["accepted"] == 1 for r in data)
        for kind, sizes, modes in [
            ("recovery", [32], ["before", "after"]),
            ("workspace", [16, 256, 1024], ["copytree", "pack", "pair", "rust"]),
            ("state", [32, 256, 2000], ["store", "rust", "journal"]),
        ]:
            for size in sizes:
                rows = [r for r in data if r["kind"] == kind and r["n"] == size]
                if kind != "recovery":
                    assert len({r["proof"] for r in rows}) == 1
                for mode, batch in groups(rows, "mode", modes, 6):
                    if kind == "recovery":
                        assert all(r["exit"] == {"before": 77, "after": 78}[mode] for r in batch)
                    if kind == "state" and size == 2000:
                        assert all(len(r["spans"]) == 16 for r in batch)
                        print(name, kind, size, mode, med(batch, "ms"))


def core():
    counts = {}
    paired = read(CORE, "paired40", 4)
    assert [r["tree"] for r in paired] == ["core-before", "core-fast", "core-fast", "core-before"]
    for tree in ("core-before", "zhan", "core-fast"):
        data = read(CORE, tree, 2)
        assert [r["files"] for r in data] == [40, 99]
        for r in data + [x for x in paired if x["tree"] == tree]:
            assert r["workers"] == 8 and r["status"] == "awaiting_review"
            assert r["files"] == r["receipts"] == r["review_queries"]
            key = tree, r["files"]
            value = r["load"], r["save"]
            assert counts.setdefault(key, value) == value
    print("loads, saves", counts)
    a, b = [mean(r["elapsed_s"] for r in paired if r["tree"] == tree) for tree in ("core-before", "core-fast")]
    print("paired40 seconds, ratio", a, b, a / b)
    data = read(CORE, "rust", 17)
    assert [r["width"] for r in data] == [2] * 10 + [1, 2, 4, 8, 16, 24, 31]
    for i, r in enumerate(data):
        assert r["status"] == "awaiting_review" and r["bytes_each"] == 12 << 20
        assert r["files"] == r["receipts"] == len(r["intervals_ns"])
        # Count intervals covering each elementary segment between distinct endpoints.
        spans = [(b-d, a+d) for a, b, d in r["intervals_ns"] if b-d < a+d]
        endpoints = sorted({t for interval in spans for t in interval})
        depths = [sum(a <= t < b for a, b in spans) for t in endpoints]
        ns = sum(v-u for u, v, depth in zip(endpoints, endpoints[1:], depths) if depth >= 2)
        assert max(depths) == r["peak_min"] and ns / 1e6 == r["overlap_min_ms"]
        if i < 10:
            assert r["files"] == 2 and ns > 0
        else:
            print("rust width, peak_min, files/s", r["width"], max(depths), round(r["files"] * 1000 / r["wall_ms"], 3))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    performance()
    core()

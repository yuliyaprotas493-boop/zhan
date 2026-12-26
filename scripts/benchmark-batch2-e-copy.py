#!/usr/bin/env python3
"""Standalone two-tree experiment. No host changes, hard links, or deferred copies."""
from concurrent.futures import ThreadPoolExecutor
import fcntl
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from performance.measure import clock, disk, mem, hardware
from stage_g.org_runner import IGNORE


def clone_probe():
    with tempfile.TemporaryFile() as src, tempfile.TemporaryFile() as dst:
        src.write(b"x"*16384)
        src.flush()
        try:
            fcntl.ioctl(dst, 0x40049409, src.fileno())  # Linux FICLONE
        except OSError as err:
            return {"supported": False, "errno": err.errno}
        dst.seek(0)
        return {"supported": dst.read() == b"x"*16384}


def trial(src, root, mode):
    trees = [root / name for name in ("base", "candidate")]

    def build(target):
        return shutil.copytree(src, target, ignore=IGNORE, symlinks=False)

    read, cpu, start = disk(), time.process_time_ns(), clock()
    if mode == "serial":
        outputs = list(map(build, trees))
    else:
        with ThreadPoolExecutor(max_workers=2) as pool:
            outputs = list(pool.map(build, trees))
    metrics = dict(ms=(clock()-start)/1e6, cpu_ms=(time.process_time_ns()-cpu)/1e6,
                   disk_bytes=disk()-read, rss_kib=mem())
    if outputs != trees or any(len(list(tree.iterdir())) != 256 for tree in trees):
        raise ValueError("tree mismatch")
    for i in range(256):
        paths = [tree / str(i) for tree in [src, *trees]]
        attrs = [p.stat() for p in paths]
        if (len({(s.st_dev, s.st_ino) for s in attrs}) != 3
                or len({(s.st_mode, s.st_size, s.st_mtime_ns) for s in attrs}) != 1
                or any(p.read_bytes() != b"0"*16384 for p in paths)):
            raise ValueError("copy mismatch")
    (trees[-1] / "0").write_bytes(b"changed")
    if any((tree / "0").read_bytes() != b"0"*16384 for tree in (src, trees[0])):
        raise ValueError("copy not isolated")
    return metrics


if __name__ == "__main__":
    errors = 0
    print(json.dumps(dict(hardware=hardware(), clone_probe=clone_probe())), flush=True)
    for i in range(12):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            for n in range(256):
                (src / str(n)).write_bytes(b"0"*16384)
            for mode in ["serial", "parallel"][::(-1 if i % 2 else 1)]:
                row = dict(pair=i, mode=mode)
                try:
                    with tempfile.TemporaryDirectory() as dst:
                        row.update(trial(src, Path(dst), mode), accepted=1)
                except Exception:
                    errors += 1
                    row.update(error=traceback.format_exc(), accepted=0)
                print(json.dumps(row), flush=True)
    sys.exit(bool(errors))

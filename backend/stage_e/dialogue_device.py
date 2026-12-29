"""One authorized local snapshot. No directory scan, process listing or cache."""
from math import isfinite
import os
from pathlib import Path
from sqlite3 import OperationalError

from .dialogue_store import check, now


def _measure(read):
    try:
        return read()
    except (AttributeError, OSError, ValueError, OverflowError):
        return None


def _memory(proc):
    # MemFree alone cannot establish how much the host can make available.
    fields = {}
    for line in (proc / "meminfo").read_text().splitlines():
        key, _, raw = line.partition(":")
        if key in ("MemTotal", "MemAvailable"):
            value, unit = raw.split()
            if unit != "kB" or not value.isdecimal():
                return None
            fields[key] = int(value) * 1024
    total, free = fields.get("MemTotal"), fields.get("MemAvailable")
    if total and free is not None and free <= total:
        return dict(total=total, available=free)


def _loads():
    values = os.getloadavg()
    if len(values) == 3 and all(isfinite(x) and x >= 0 for x in values):
        return list(values)


def _groups(proc, root):
    # Like the elastic planner, stay within the visible v2 hierarchy.
    path = next((s[3:] for s in (proc / "self/cgroup").read_text().splitlines()
                 if s.startswith("0::")), "")
    if not path.startswith("/") or ".." in Path(path).parts:
        return None
    root = root.resolve(strict=True)
    current = (root / path.lstrip("/")).resolve(strict=True)
    if not current.is_relative_to(root) or not current.is_dir():
        return None
    groups = [current]
    while groups[-1] != root:
        groups.append(groups[-1].parent)
    return groups


def _limit(groups, name):
    ceilings = []
    for group in groups:
        raw = (group / name).read_text().strip()
        period = 1
        if name == "cpu.max":
            raw, duration = raw.split()
            period = int(duration)
            if period <= 0:
                return None
        if raw != "max":
            if not raw.isdecimal() or (name == "cpu.max" and not int(raw)):
                return None
            ceilings.append(int(raw)/period if name == "cpu.max" else int(raw))
    return min(ceilings, default="max")


def _running(proc=Path("/proc"), root=Path("/sys/fs/cgroup")):
    groups = _measure(lambda: _groups(proc, root))
    result = dict(affinity=_measure(lambda: len(os.sched_getaffinity(0))),
                  cpu=None, memory=None, current=None)
    if groups:
        used = _measure(lambda: int((groups[0] / "memory.current").read_text()))
        result.update(cpu=_measure(lambda: _limit(groups, "cpu.max")),
                      memory=_measure(lambda: _limit(groups, "memory.max")),
                      current=used if used is not None and used >= 0 else None)
    return result


def _volume(path):
    stat = os.statvfs(path)
    if stat.f_frsize > 0 and 0 <= stat.f_bavail <= stat.f_blocks and stat.f_blocks:
        return dict(total=stat.f_blocks*stat.f_frsize, available=stat.f_bavail*stat.f_frsize)


def _space(db):
    # Only aggregate pages from this connection's main database. Never return
    # its filename or enumerate adjacent owner partitions.
    try:
        size, path = db.execute("""SELECT page_count*page_size,file FROM pragma_page_count,
            pragma_page_size,pragma_database_list WHERE name='main'""").fetchone()
    except OperationalError:
        return dict(journal=None, volume=None)
    return dict(journal=size, volume=_measure(lambda: _volume(path)) if path else None)


def handle(host, body):
    check(body is None, "设备信息仅支持查看。")
    with host.deliberations._db() as db:
        machine = dict(cpus=_measure(os.cpu_count), load=_measure(_loads),
                       memory=_measure(lambda: _memory(Path("/proc"))))
        return dict(version=1, actionAllowed=False, host=machine, group=_running(), space=_space(db), at=now())

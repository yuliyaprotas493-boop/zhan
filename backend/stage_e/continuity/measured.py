"""Linux verification command measurements bound to this invocation, with bounded output tails."""
import logging
import os
from pathlib import Path
import selectors
import signal
import subprocess
import time


def _proc_table() -> dict[int, tuple[int, int]]:
    """pid -> (ppid, rss_bytes) for readable processes."""
    table = {}
    page = os.sysconf("SC_PAGE_SIZE")
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat", "rb") as f:
                stat = f.read().decode("utf-8", "replace")
            rp = stat.rfind(")")
            fields = stat[rp + 2:].split()
            ppid = int(fields[1])
            with open(f"/proc/{name}/statm", "rb") as f:
                rss_pages = int(f.read().split()[1])
            table[int(name)] = (ppid, rss_pages * page)
        except (OSError, ValueError, IndexError) as error:
            logging.debug("Process %s unavailable during RSS sample (%s)", name, type(error).__name__)
    return table


def _tree(table: dict[int, tuple[int, int]], root_pid: int) -> list[int]:
    children: dict[int, list[int]] = {}
    for pid, (ppid, _) in table.items():
        children.setdefault(ppid, []).append(pid)
    out, stack = [], [root_pid]
    while stack:
        p = stack.pop()
        if p in table:
            out.append(p)
        stack.extend(children.get(p, []))
    return out


def _read(selected, key):
    try:
        data = os.read(key.fd, 65536)
    except BlockingIOError:
        return False
    if not data:
        selected.unregister(key.fileobj)
        return False
    key.data.extend(data)
    del key.data[:-4000]
    return True


def _monitor(proc, timeout_at, interval):
    """Reap only proc.pid. A cumulative RUSAGE_CHILDREN high water mark leaks across tasks."""
    out, err = bytearray(), bytearray()
    peak, count, sample_at = 0, 1, 0
    timed_out = False
    with selectors.DefaultSelector() as selected:
        for pipe, tail in ((proc.stdout, out), (proc.stderr, err)):
            os.set_blocking(pipe.fileno(), False)
            selected.register(pipe, selectors.EVENT_READ, tail)
        while True:
            pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
            if pid:
                proc.returncode = os.waitstatus_to_exitcode(status)
                # The direct writer has exited. Drain any buffered data, never
                # block on a pipe a different process is still holding open.
                for key in list(selected.get_map().values()):
                    for _ in range(32):
                        if not _read(selected, key):
                            break
                return usage, peak, count, timed_out, out, err
            now = time.monotonic()
            if now >= timeout_at and not timed_out:
                timed_out = True
                os.killpg(proc.pid, signal.SIGKILL)
            if now >= sample_at:
                table = _proc_table()
                pids = _tree(table, proc.pid)
                peak = max(peak, sum(table[p][1] for p in pids))
                count = max(count, len(pids))
                sample_at = time.monotonic() + interval
            until = sample_at if timed_out else min(timeout_at, sample_at)
            for key, _ in selected.select(max(0, until - time.monotonic())):
                _read(selected, key)


def run_measured(argv: list[str], *, cwd: Path | None = None, timeout: float = 600,
                 env: dict | None = None, sample_interval: float = 0.02) -> dict:
    """Measure tree samples and the OS peak for the exact command, including very short runs."""
    start = time.monotonic()
    proc = subprocess.Popen(argv, cwd=cwd, env=env, start_new_session=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        usage, sampled, count, expired, out, err = _monitor(proc, start + timeout, sample_interval)
    finally:
        if proc.returncode is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()
        proc.stderr.close()
    peak = usage.ru_maxrss * 1024
    return {
        "argv": argv, "exit_code": proc.returncode, "timed_out": expired,
        "wall_ms": round((time.monotonic() - start) * 1000),
        "peak_tree_rss_bytes": max(sampled, peak), "sampled_tree_rss_bytes": sampled,
        "peak_tree_processes": count, "children_maxrss_bytes": peak,
        "cpu_ms": round((usage.ru_utime + usage.ru_stime) * 1000),
        "stdout_tail": out.decode("utf-8", "replace"), "stderr_tail": err.decode("utf-8", "replace"),
    }

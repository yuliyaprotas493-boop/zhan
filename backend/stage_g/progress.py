"""Run a seat process while watching the candidate for progress.

A seat that has not changed any candidate file after STAGE_G_STALL_SEC seconds (default 40) is
stopped and reported as stalled, so later seats are not delayed by investigation that never writes.
Once the candidate has changed, the stall rule no longer applies; the hard timeout still does.
"""
from __future__ import annotations

import hashlib
import os
import signal
import subprocess
import time
from pathlib import Path

SKIP = {".git", "__pycache__", "node_modules", "target"}


def candidate_fingerprint(root: Path) -> str:
    h = hashlib.sha256()
    root = Path(root)
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if any(part in SKIP for part in rel.parts) or p.suffix in (".pyc", ".pyo"):
            continue
        if p.is_file() and not p.is_symlink():
            st = p.stat()
            h.update(rel.as_posix().encode() + b"\0" + str(st.st_size).encode() + b"\0" + str(st.st_mtime_ns).encode())
    return h.hexdigest()


def stall_seconds() -> float:
    try:
        return float(os.environ.get("STAGE_G_STALL_SEC", "40"))
    except ValueError:
        return 40.0


def run_watched(argv: list[str], *, candidate: Path, timeout_sec: int, env: dict | None = None,
                cwd: str | None = None, stall_sec: float | None = None) -> dict:
    limit = stall_seconds() if stall_sec is None else stall_sec
    before = candidate_fingerprint(candidate)
    t0 = time.monotonic()
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                            text=True, errors="replace", env=env, cwd=cwd, start_new_session=True)
    stalled = timed_out = False
    changed = False
    while True:
        try:
            out, err = proc.communicate(timeout=2)
            break
        except subprocess.TimeoutExpired:
            elapsed = time.monotonic() - t0
            if not changed and candidate_fingerprint(candidate) != before:
                changed = True
            if elapsed >= timeout_sec or (limit > 0 and not changed and elapsed >= limit):
                stalled = limit > 0 and not changed and elapsed >= limit and elapsed < timeout_sec
                timed_out = not stalled
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except OSError:
                    pass
                try:
                    out, err = proc.communicate(timeout=8)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except OSError:
                        pass
                    out, err = proc.communicate()
                break
    return {"returncode": proc.returncode, "stdout": out or "", "stderr": err or "",
            "timedOut": timed_out, "stalled": stalled, "candidateChanged": changed or candidate_fingerprint(candidate) != before,
            "wallSec": round(time.monotonic() - t0, 1)}

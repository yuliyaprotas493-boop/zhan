"""Launch one real mini-swe-agent seat (upstream 3.1.0) in bwrap, chained to the shared budget proxy."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
RUNNER = BACKEND / "miniswe_adapter" / "runner.py"
VENV_PY = Path("/workspace/stage-f-evidence/indep/.venv/bin/python")

# Runs the unmodified adapter runner, only selecting the seat's model from MINISWE_MODEL.
LAUNCH = r'''
import os, runpy, sys
sys.path.insert(0, os.path.dirname(sys.argv[1]))
import miniswe_adapter.runner as r
_orig = r.LitellmModel
def _model(*a, **k):
    m = os.environ.get("MINISWE_MODEL")
    if m:
        k["model_name"] = "openai/" + m
    mk = k.get("model_kwargs")
    if isinstance(mk, dict):
        mk["max_tokens"] = int(os.environ.get("STAGE_G_SEAT_MAX_OUT", "4096"))
    return _orig(*a, **k)
r.LitellmModel = _model
sys.argv = [sys.argv[1]] + sys.argv[2:]
runpy.run_path(sys.argv[0], run_name="__main__")
'''


def python() -> str:
    return str(VENV_PY) if VENV_PY.is_file() else sys.executable


def run_seat(seat_run_dir: Path, candidate: Path, task: str, *, model: str, shared_proxy_base: str,
             max_steps: int, max_tokens: int, timeout_sec: int = 1800) -> dict:
    seat_run_dir = Path(seat_run_dir)
    seat_run_dir.mkdir(parents=True, exist_ok=True)
    task_file = seat_run_dir / "task.txt"
    task_file.write_text(task, encoding="utf-8")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", "/tmp"),
           "LANG": "C.UTF-8", "MSWEA_SILENT_STARTUP": "1",
           "MINISWE_API_BASE": shared_proxy_base, "MINISWE_KEY_ENV": "STAGE_G_SEAT_PLACEHOLDER",
           "STAGE_G_SEAT_PLACEHOLDER": "proxy-managed-placeholder",
           "MINISWE_MODEL": model, "MINISWE_MAX_STEPS": str(max(1, int(max_steps))),
           "MINISWE_MAX_TOKENS": str(max(1, int(max_tokens) * 2)),
           "MINISWE_E_GOAL_ID": "stage-g-" + seat_run_dir.name}
    t0 = time.monotonic()
    try:
        p = subprocess.run([python(), "-c", LAUNCH, str(RUNNER), str(seat_run_dir), str(candidate), str(task_file)],
                           capture_output=True, text=True, timeout=timeout_sec, env=env, cwd=str(BACKEND))
        rc, out, err = p.returncode, p.stdout, p.stderr
        timed_out = False
    except subprocess.TimeoutExpired as e:
        rc, timed_out = None, True
        out = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = e.stderr.decode(errors="replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
    wall = round(time.monotonic() - t0, 1)
    info = None
    for line in reversed((out or "").splitlines()):
        try:
            info = json.loads(line)
            break
        except ValueError:
            continue
    (seat_run_dir / "seat-stdout.txt").write_text(out or "", encoding="utf-8")
    (seat_run_dir / "seat-stderr.txt").write_text((err or "")[-20000:], encoding="utf-8")
    exit_status = (info or {}).get("exitStatus")
    summary = ""
    traj = seat_run_dir / "trajectory.json"
    if traj.exists():
        try:
            msgs = json.loads(traj.read_text(encoding="utf-8")).get("messages") or []
            for m in reversed(msgs):
                if m.get("role") in ("exit", "assistant") and m.get("content"):
                    summary = str(m.get("content"))[:2000]
                    break
        except (OSError, ValueError):
            pass
    return {"returncode": rc, "timedOut": timed_out, "exitStatus": exit_status, "wallSec": wall,
            "summary": summary,
            "usage": (info or {}).get("usage"), "stops": (info or {}).get("stops"),
            "stderrTail": (err or "")[-1500:], "model": model}

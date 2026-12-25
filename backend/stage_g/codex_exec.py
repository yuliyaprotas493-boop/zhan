"""Codex CLI seat executor (external mature agent, @openai/codex 0.180.0), non-interactive `codex exec`.

Codex talks the Responses API to the shared Stage G budget proxy (loopback), which reserves/settles every
call against the unified ledger and injects the real key in memory. Codex itself only sees a placeholder.
Codex runs inside bubblewrap: only the candidate copy is writable, the host key and evidence dirs are not
visible. Outer bwrap keeps --share-net so codex reaches the loopback proxy; empirically verified
that commands inside codex -s workspace-write are blocked from all sockets (external IP, DNS, and
loopback HTTP/bind all fail with EPERM/gaierror). Web search is disabled (provider rejects it).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

CODEX_BIN = Path("/workspace/stage-g-tools/node_modules/.bin/codex")
PLACEHOLDER = "proxy-managed-placeholder"


def codex_version() -> str | None:
    if not CODEX_BIN.is_file():
        return None
    try:
        p = subprocess.run([str(CODEX_BIN), "--version"], capture_output=True, text=True, timeout=30)
        return p.stdout.strip() or None
    except Exception:  # noqa: BLE001
        return None


def _config(home: Path, proxy_base: str, model: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(
        f'model = "{model}"\nmodel_provider = "stage_g_proxy"\napproval_policy = "never"\n'
        'web_search = "disabled"\n\n[model_providers.stage_g_proxy]\nname = "stage-g-budget-proxy"\n'
        f'base_url = "{proxy_base}"\nenv_key = "STAGE_G_CODEX_PLACEHOLDER"\nwire_api = "responses"\n',
        encoding="utf-8")


def bwrap_argv(candidate: Path, home: Path, inner: list[str]) -> list[str]:
    argv = ["bwrap", "--unshare-all", "--share-net", "--die-with-parent", "--new-session", "--clearenv"]
    for p in ("/usr", "/lib", "/lib64", "/bin", "/sbin", "/usr/local"):
        if os.path.exists(p):
            argv += ["--ro-bind", p, p]
    tools = CODEX_BIN.resolve().parents[3]  # node_modules root holding @openai/codex (read-only)
    if tools.is_dir():
        argv += ["--ro-bind", str(tools), str(tools)]
    argv += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
             "--bind", str(candidate), "/work", "--bind", str(home), "/codex-home", "--chdir", "/work",
             "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin", "--setenv", "HOME", "/tmp",
             "--setenv", "CODEX_HOME", "/codex-home", "--setenv", "LANG", "C.UTF-8",
             "--setenv", "STAGE_G_CODEX_PLACEHOLDER", PLACEHOLDER, "--"] + inner
    return argv


def run_codex_seat(seat_run_dir: Path, candidate: Path, task: str, *, model: str, shared_proxy_base: str,
                   max_steps: int, max_tokens: int, timeout_sec: int = 1800) -> dict:
    seat_run_dir = Path(seat_run_dir).resolve()
    seat_run_dir.mkdir(parents=True, exist_ok=True)
    candidate = Path(candidate).resolve()
    home = seat_run_dir / "codex-home"
    _config(home, shared_proxy_base, model)
    last = seat_run_dir / "last-message.txt"
    inner = [str(CODEX_BIN), "exec", "--skip-git-repo-check", "--ephemeral", "--json", "--web-search", "disabled",
             "-s", "workspace-write", "-m", model, "-C", "/work", "-o", "/codex-home/last-message.txt",
             task + "\n\nHost limits: at most about " + str(max_steps) + " model turns are budgeted for this seat."]
    t0 = time.monotonic()
    try:
        p = subprocess.run(bwrap_argv(candidate, home, inner), capture_output=True, text=True, errors="replace",
                           timeout=timeout_sec, stdin=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin"})
        rc, out, err, timed_out = p.returncode, p.stdout, p.stderr, False
    except subprocess.TimeoutExpired as e:
        rc, timed_out = None, True
        out = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = e.stderr.decode(errors="replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
    wall = round(time.monotonic() - t0, 1)
    (seat_run_dir / "codex-events.jsonl").write_text(out or "", encoding="utf-8")
    (seat_run_dir / "codex-stderr.txt").write_text((err or "")[-20000:], encoding="utf-8")
    turns, usage, failed = 0, {"input_tokens": 0, "output_tokens": 0}, False
    for line in (out or "").splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "turn.completed":
            turns += 1
            u = ev.get("usage") or {}
            usage["input_tokens"] += int(u.get("input_tokens") or 0)
            usage["output_tokens"] += int(u.get("output_tokens") or 0)
        if ev.get("type") in ("turn.failed", "error"):
            failed = True
    src_last = home / "last-message.txt"
    if src_last.exists():
        shutil.copyfile(src_last, last)
    ok = rc == 0 and turns > 0 and not timed_out
    summary = last.read_text(encoding="utf-8", errors="replace")[:2000] if last.exists() else ""
    return {"returncode": 0 if ok else (rc if rc not in (0, None) else 1), "timedOut": timed_out,
            "summary": summary,
            "exitStatus": "Submitted" if ok else ("turn_failed" if failed else f"codex_rc_{rc}"),
            "wallSec": wall, "executor": "codex-cli", "turns": turns, "codexReportedUsage": usage,
            "stderrTail": (err or "")[-1500:], "model": model}

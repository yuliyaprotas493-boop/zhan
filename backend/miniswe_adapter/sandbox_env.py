"""bwrap candidate-workspace environment implementing mini-swe-agent's Environment protocol.

Every agent shell action runs in bubblewrap with only the isolated candidate copy bound (at /work),
a cleared environment (no host secrets), no network, and no view of host verifier or evidence paths.
"""
from __future__ import annotations

import os
import platform
import subprocess
from pathlib import Path
from typing import Any

from minisweagent.exceptions import InterruptAgentFlow, Submitted

MAX_HEAD = 2500
MAX_TAIL = 2500


class GateStopped(InterruptAgentFlow):
    """Raised by adapters when D authority or budget refuses the next real action."""


def bound_output(text: str, head: int = MAX_HEAD, tail: int = MAX_TAIL) -> tuple[str, int]:
    text = text or ""
    if len(text) <= head + tail:
        return text, 0
    elided = len(text) - head - tail
    return text[:head] + f"\n...[{elided} chars elided by host adapter]...\n" + text[-tail:], elided


class BwrapCandidateEnvironment:
    def __init__(self, candidate_dir: str | Path, *, gate=None, on_action=None, timeout: int = 120,
                 head: int = MAX_HEAD, tail: int = MAX_TAIL):
        self.candidate = Path(candidate_dir).resolve()
        self.gate = gate
        self.on_action = on_action
        self.timeout = timeout
        self.head, self.tail = head, tail
        self.actions = 0
        self.config = {"cwd": "/work", "timeout": timeout, "isolation": "bwrap"}

    def bwrap_argv(self, command: str) -> list[str]:
        argv = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
        for p in ("/usr", "/lib", "/lib64", "/bin", "/sbin"):
            if os.path.exists(p):
                argv += ["--ro-bind", p, p]
        argv += ["--symlink", "usr/bin", "/usr/bin"] if not os.path.exists("/usr/bin") else []
        argv += ["--ro-bind", "/etc/ssl", "/etc/ssl"] if os.path.exists("/etc/ssl") else []
        argv += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
                 "--bind", str(self.candidate), "/work", "--chdir", "/work",
                 "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin", "--setenv", "HOME", "/tmp",
                 "--setenv", "LANG", "C.UTF-8", "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
                 "bash", "-c", command]
        return argv

    def execute(self, action: dict, cwd: str = "", *, timeout: int | None = None) -> dict[str, Any]:
        command = action.get("command", "")
        if self.gate is not None:
            decision = self.gate("sandbox_run", {"command": command[:500]})
            if not decision.get("allowed"):
                raise GateStopped({"role": "exit", "content": "GateStopped",
                                   "extra": {"exit_status": "GateStopped", "submission": "",
                                             "gate": decision}})
        self.actions += 1
        try:
            p = subprocess.run(self.bwrap_argv(command), capture_output=True, text=True, errors="replace",
                               timeout=timeout or self.timeout, env={"PATH": "/usr/bin:/bin"})
            raw, rc, exc = (p.stdout or "") + (p.stderr or ""), p.returncode, ""
        except subprocess.TimeoutExpired as e:
            raw = (e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or ""))
            rc, exc = -1, f"timeout after {timeout or self.timeout}s"
        except Exception as e:  # noqa: BLE001
            raw, rc, exc = "", -1, f"{type(e).__name__}: {e}"
        out, elided = bound_output(raw, self.head, self.tail)
        result = {"output": out, "returncode": rc, "exception_info": exc}
        if elided:
            result["extra"] = {"elidedChars": elided, "rawChars": len(raw)}
        if self.on_action is not None:
            self.on_action({"n": self.actions, "command": command, "returncode": rc, "rawChars": len(raw),
                            "elidedChars": elided})
        lines = raw.lstrip().splitlines(keepends=True)
        if lines and lines[0].strip() == "COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT" and rc == 0:
            raise Submitted({"role": "exit", "content": "".join(lines[1:]),
                             "extra": {"exit_status": "Submitted", "submission": "".join(lines[1:])}})
        return result

    def get_template_vars(self, **kwargs) -> dict[str, Any]:
        return {**platform.uname()._asdict(), "cwd": "/work", **kwargs}

    def serialize(self) -> dict:
        return {"info": {"config": {"environment": self.config,
                                    "environment_type": "miniswe_adapter.sandbox_env.BwrapCandidateEnvironment"}}}

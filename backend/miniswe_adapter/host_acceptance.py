"""Independent host acceptance for mini-swe-agent adapter runs. Runs outside the sandbox.

Binds the verdict to the exact candidateRevision and enforces BOTH functional checks and repo size/safety
gates (legacy size ratchet from docs/size-ratchet.json, new-file <= 400 lines / 30720 bytes, secret scan).
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
from stage_e.evidence_progress import candidate_revision  # noqa: E402

SKIP_PARTS = {".git", "__pycache__", ".stage_e_logs", "target", "node_modules"}
SECRET_RX = re.compile(r"(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16})")


def _files(root: Path) -> dict[str, Path]:
    out = {}
    for p in root.rglob("*"):
        rel = p.relative_to(root)
        if any(part in SKIP_PARTS for part in rel.parts) or p.suffix in (".pyc", ".pyo"):
            continue
        if p.is_file() and not p.is_symlink():
            out[rel.as_posix()] = p
    return out


def _lines(p: Path) -> int:
    return len(p.read_bytes().splitlines())


def size_and_safety_gate(base_dir: Path, candidate: Path, ratchet_path: Path) -> dict:
    ratchet = json.loads(Path(ratchet_path).read_text(encoding="utf-8"))
    ceilings = ratchet.get("legacy_ceilings", {})
    max_lines, max_bytes = int(ratchet.get("new_file_max_lines", 400)), int(ratchet.get("new_file_max_bytes", 30720))
    base, cand = _files(Path(base_dir)), _files(Path(candidate))
    changed = sorted(k for k in cand if k not in base or base[k].read_bytes() != cand[k].read_bytes())
    deleted = sorted(k for k in base if k not in cand)
    violations = []
    for rel in changed:
        p = cand[rel]
        size, lines = p.stat().st_size, _lines(p)
        if rel in ceilings:
            c = ceilings[rel]
            if lines > int(c["lines"]) or size > int(c["bytes"]):
                violations.append({"path": rel, "rule": "legacy_size_ratchet", "lines": lines, "bytes": size,
                                   "ceilingLines": c["lines"], "ceilingBytes": c["bytes"]})
        elif rel not in base and p.suffix in (".py", ".ts", ".tsx", ".rs", ".mjs"):
            if lines > max_lines or size > max_bytes:
                violations.append({"path": rel, "rule": "new_file_limit", "lines": lines, "bytes": size})
        if rel.startswith("src/"):
            violations.append({"path": rel, "rule": "frontend_src_modified"})
        try:
            if SECRET_RX.search(p.read_text(encoding="utf-8", errors="ignore")):
                violations.append({"path": rel, "rule": "secret_shape"})
        except OSError:
            pass
    return {"changedFiles": changed, "deletedFiles": deleted, "violations": violations, "passed": not violations}


def run_functional(candidate: Path, checks: list[dict]) -> list[dict]:
    results = []
    for c in checks:
        try:
            p = subprocess.run(["bash", "-c", c["command"]], cwd=str(candidate), capture_output=True, text=True,
                               timeout=int(c.get("timeoutSec", 300)))
            ok = p.returncode == int(c.get("expectExitCode", 0))
            tail = (p.stdout + p.stderr)[-1500:]
        except subprocess.TimeoutExpired:
            ok, tail = False, "timeout"
        results.append({"id": c["id"], "passed": ok, "outputTail": tail})
    return results


def accept(base_dir: Path, candidate: Path, checks: list[dict], ratchet_path: Path,
           expected_revision: str | None = None) -> dict:
    rev_before = candidate_revision(candidate)
    functional = run_functional(candidate, checks)
    gates = size_and_safety_gate(base_dir, candidate, ratchet_path)
    rev_after = candidate_revision(candidate)
    stable = rev_before == rev_after
    bound_ok = expected_revision is None or expected_revision == rev_after
    func_ok = all(r["passed"] for r in functional) and bool(functional)
    return {"candidateRevision": rev_after, "revisionStableDuringAcceptance": stable,
            "expectedRevision": expected_revision, "revisionBindingOk": bound_ok,
            "functional": functional, "functionalPassed": func_ok, "sizeAndSafetyGate": gates,
            "passed": bool(func_ok and gates["passed"] and stable and bound_ok),
            "verdictNote": "passed requires functional checks AND size/safety gates AND stable bound candidateRevision"}


if __name__ == "__main__":
    spec = json.loads(Path(sys.argv[4]).read_text(encoding="utf-8"))
    res = accept(Path(sys.argv[1]), Path(sys.argv[2]), spec["checks"], Path(sys.argv[3]),
                 sys.argv[5] if len(sys.argv) > 5 else None)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    sys.exit(0 if res["passed"] else 1)

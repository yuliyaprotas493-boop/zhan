"""Stage E 集成 · 执行桥：把内核单元翻译为 gen-runtime/1 请求，在真实 bwrap 沙箱执行。

grant 由宿主（本模块）依据用户授权签发，提案不能扩大授权：只开放本机零费用能力、
默认要求 bwrap 沙箱、禁止网络。回执原样落盘，保留 status/exitCode/stdout/stderr/
peakTreeRssKb/durationMs 与产物 SHA-256。
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .planner import RUNTIME_BIN, sha256_file

GRANTED = ["fn.fs.write", "fn.fs.read", "fn.text.stats", "fn.sha256", "fn.fs.list",
           "cmd.python3", "cmd.node", "svc.python-http"]
TIERS = ["function", "module", "command", "service"]


def catalog() -> list[dict]:
    p = subprocess.run([str(RUNTIME_BIN), "catalog"], capture_output=True, text=True, timeout=30)
    try:
        return json.loads(p.stdout).get("capabilities", [])
    except json.JSONDecodeError:
        return []


def invoke(invocation_id: str, run: dict, workspace: Path, state_dir: Path) -> dict:
    cap = run["capabilityId"]
    req = {"invocationId": invocation_id, "capabilityId": cap, "input": run.get("input", {}),
           "limits": {"timeoutMs": run.get("timeoutMs", 30000), "memoryMb": run.get("memoryMb", 512)},
           "grant": {"capabilities": GRANTED, "tiers": TIERS, "maxEffect": "exec",
                     "workspace": str(workspace.resolve()), "allowNetwork": False, "sandbox": "required"}}
    state_dir.mkdir(parents=True, exist_ok=True)
    p = subprocess.run([str(RUNTIME_BIN), "invoke", "--stdin", "--state-dir", str(state_dir)],
                       input=json.dumps(req, ensure_ascii=False), capture_output=True, text=True, timeout=120)
    try:
        receipt = json.loads(p.stdout)
    except json.JSONDecodeError:
        receipt = {"status": "unknown", "reason": (p.stderr or p.stdout)[:400]}
    receipt["_exit"] = p.returncode
    if p.returncode == 5 and receipt.get("status") == "resource_rejected":
        # Preserve the runtime's actual output for the trusted receiver. This
        # is not a started invocation and has no durable execution receipt.
        receipt["_refusal_stdout"] = p.stdout
    if run.get("saveOutput") and receipt.get("status") == "succeeded":
        out = workspace / run["saveOutput"]
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(receipt.get("output"), ensure_ascii=False, indent=1), encoding="utf-8")
    receipt["_artifacts"] = []
    for rel in run.get("outputs", []):
        f = workspace / rel
        if f.is_file():
            receipt["_artifacts"].append({"path": rel, "sha256": sha256_file(f), "bytes": f.stat().st_size})
    return receipt


def read_receipt(invocation_id: str, state_dir: Path) -> dict | None:
    f = state_dir / "receipts" / f"{invocation_id}.json"
    if f.is_file():
        return json.loads(f.read_text("utf-8"))
    if (state_dir / "started" / invocation_id).exists():
        return {"invocationId": invocation_id, "status": "unknown"}
    return None


def recorded(meta: dict) -> list[dict]:
    """Align displayed receipts with capsule calls. Keep the full journal for reconciliation."""
    return [r for r in meta["receipts"].values()
            if isinstance(r.get("invocationId"), str) and r["invocationId"].strip() and "refusalReceipt" not in r]


def summarize(receipt: dict) -> dict:
    return {k: receipt.get(k) for k in ("invocationId", "capabilityId", "tier", "status", "reason", "sandbox",
                                        "exitCode", "peakTreeRssKb", "durationMs", "processDurationMs")} | {
        "stdout": (receipt.get("stdout") or "")[:600], "stderr": (receipt.get("stderr") or "")[:600],
        "artifacts": receipt.get("_artifacts", [])}

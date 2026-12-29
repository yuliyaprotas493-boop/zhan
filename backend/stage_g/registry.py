"""Stage G real capability & resource registry.

Discovers only what can be observed: presence of the authorized key env var, the live
`GET /v1/models` listing (zero-cost, only when requested), the mature mini-swe-agent executor,
bubblewrap isolation, and workspace boundaries. A model that is *listed* is not thereby proven
callable: listing yields status "unverified"; "available" is only set from a recorded real call.
Nothing here fabricates online status, seats, prices or capabilities. Unknown cost stays null.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

API_BASE = "https://api.openai-next.com/v1"
KEY_ENV = "STAGE_E_TEST_API_KEY"
VENV_PY = Path("/workspace/stage-f-evidence/indep/.venv/bin/python")
REPO = Path(__file__).resolve().parents[2]

EVIDENCE = REPO / "docs" / "stage-g" / "evidence" / "capability-probes.json"


def recorded_probes() -> list[dict]:
    """Real call receipts recorded by earlier probes/runs (docs evidence), used to mark models callable."""
    try:
        doc = json.loads(EVIDENCE.read_text(encoding="utf-8"))
        return [r for r in doc.get("modelCalls", []) if isinstance(r, dict)]
    except (OSError, ValueError):
        return []


FAMILY_PREFIXES = (
    ("deepseek", "deepseek"), ("claude", "anthropic"), ("gpt", "openai"), ("chatgpt", "openai"),
    ("o1", "openai"), ("o3", "openai"), ("o4", "openai"), ("gemini", "google"), ("gemma", "google"),
    ("glm", "zhipu"), ("qwen", "alibaba"), ("kimi", "moonshot"), ("minimax", "minimax"),
    ("grok", "xai"), ("doubao", "bytedance"), ("llama", "meta"), ("ernie", "baidu"), ("yi-", "01ai"),
)


def model_family(model: str) -> str:
    m = (model or "").lower().split("/")[-1]
    for prefix, fam in FAMILY_PREFIXES:
        if m.startswith(prefix):
            return fam
    return "unknown"


def review_independence(worker_models: list[str], reviewer_model: str | None) -> str:
    """cross_family ONLY if the reviewer family differs from every worker family; else same_family."""
    if not reviewer_model:
        return "not_reviewed"
    rf = model_family(reviewer_model)
    wf = {model_family(w) for w in worker_models if w}
    if rf == "unknown" or "unknown" in wf or not wf:
        return "same_family" if rf in wf else "unknown_family"
    return "same_family" if rf in wf else "cross_family"


def probe_models(timeout: float = 20.0, api_base: str = API_BASE) -> dict:
    """Zero-cost GET /v1/models. Returns honest HTTP status; never returns or logs the key."""
    key = os.environ.get(KEY_ENV, "")
    out = {"endpoint": api_base.rstrip("/") + "/models", "keyEnvPresent": bool(key), "httpStatus": None,
           "models": [], "error": None, "probedAt": int(time.time())}
    if not key:
        out["error"] = "key_env_missing"
        return out
    req = urllib.request.Request(out["endpoint"], headers={"Authorization": "Bearer " + key,
                                                           "User-Agent": "curl/8.5.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out["httpStatus"] = r.status
            body = r.read()
    except urllib.error.HTTPError as e:
        out["httpStatus"] = e.code
        out["error"] = "http_error"
        return out
    except Exception as e:  # noqa: BLE001
        out["error"] = "transport_error:" + type(e).__name__
        return out
    try:
        doc = json.loads(body)
        rows = doc.get("data", doc) if isinstance(doc, dict) else doc
        out["models"] = sorted(str(x.get("id")) for x in rows if isinstance(x, dict) and x.get("id"))
    except (ValueError, TypeError, AttributeError):
        out["error"] = "unparseable_response"
    return out


def _executor_probe() -> dict:
    info = {"id": "mini-swe-agent", "kind": "mature_executor", "python": str(VENV_PY),
            "venvPresent": VENV_PY.is_file(), "version": None, "status": "unavailable"}
    if VENV_PY.is_file():
        try:
            p = subprocess.run([str(VENV_PY), "-c",
                                "import importlib.metadata as m; print(m.version('mini-swe-agent'))"],
                               capture_output=True, text=True, timeout=60,
                               env={"PATH": "/usr/bin:/bin", "MSWEA_SILENT_STARTUP": "1",
                                    "HOME": os.environ.get("HOME", "/tmp")})
            if p.returncode == 0:
                info["version"] = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else None
                info["status"] = "available"
            else:
                info["error"] = (p.stderr or "")[-300:]
        except Exception as e:  # noqa: BLE001
            info["error"] = type(e).__name__
    bwrap = shutil.which("bwrap")
    iso = {"id": "bubblewrap", "kind": "sandbox", "path": bwrap, "status": "unavailable", "version": None}
    if bwrap:
        try:
            argv = [bwrap, "--unshare-all", "--die-with-parent", "--clearenv"]
            for d in ("/usr", "/lib", "/lib64", "/bin", "/sbin"):
                if os.path.exists(d):
                    argv += ["--ro-bind", d, d]
            argv += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "true"]
            p = subprocess.run(argv, capture_output=True, text=True, timeout=30)
            iso["status"] = "available" if p.returncode == 0 else "unavailable"
            if p.returncode != 0:
                iso["error"] = (p.stderr or "")[-200:]
            v = subprocess.run([bwrap, "--version"], capture_output=True, text=True, timeout=10)
            iso["version"] = v.stdout.strip() or None
        except Exception as e:  # noqa: BLE001
            iso["error"] = type(e).__name__
    return {"executor": info, "sandbox": iso}


def authorized_workspaces() -> list[str]:
    raw = os.environ.get("STAGE_G_AUTHORIZED_WORKSPACES", "")
    return [str(Path(p).resolve()) for p in raw.split(os.pathsep) if p.strip()]


def executor_model_telemetry() -> list[dict]:
    """Empirical (executor, model) hints from recorded probes and prior Stage G runs. No invented values."""
    rows: dict[tuple, dict] = {}
    try:
        probes = json.loads(EVIDENCE.read_text(encoding="utf-8")).get("modelCalls", [])
    except (OSError, ValueError):
        probes = []
    for r in probes:
        if not isinstance(r, dict) or not r.get("model"):
            continue
        key = (r.get("executor") or "direct-host-probe", r["model"])
        row = rows.setdefault(key, {"executor": key[0], "model": key[1], "family": model_family(key[1]),
                                    "probeOk": None, "probeWallMs": None, "seatRuns": 0, "seatChangedFiles": 0,
                                    "seatWallSec": [], "seatTokens": []})
        if r.get("executor") in (None, "direct-host-probe"):
            row["probeOk"] = bool(r.get("ok"))
            row["probeWallMs"] = r.get("wallMs")
    evdir = EVIDENCE.parent
    for org in sorted(evdir.glob("benchmark-*/org.json")):
        try:
            doc = json.loads(org.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for seat in doc.get("seats") or []:
            ex, model = seat.get("executor"), seat.get("model")
            if not ex or not model or ex == "test-double":
                continue
            key = (ex, model)
            row = rows.setdefault(key, {"executor": ex, "model": model, "family": model_family(model),
                                        "probeOk": None, "probeWallMs": None, "seatRuns": 0, "seatChangedFiles": 0,
                                        "seatWallSec": [], "seatTokens": []})
            row["seatRuns"] += 1
            ch = seat.get("changes") or {}
            if ch.get("added") or ch.get("modified") or ch.get("deleted"):
                row["seatChangedFiles"] += 1
            if isinstance(seat.get("wallSec"), (int, float)):
                row["seatWallSec"].append(seat["wallSec"])
            if isinstance(seat.get("tokens"), int):
                row["seatTokens"].append(seat["tokens"])
    out = []
    for row in rows.values():
        walls, toks = row.pop("seatWallSec"), row.pop("seatTokens")
        row["meanSeatWallSec"] = round(sum(walls) / len(walls), 1) if walls else None
        row["meanSeatTokens"] = int(sum(toks) / len(toks)) if toks else None
        row["progressRate"] = round(row["seatChangedFiles"] / row["seatRuns"], 2) if row["seatRuns"] else None
        out.append(row)
    return sorted(out, key=lambda r: (r["executor"], r["model"]))


def build_registry(live_probe: bool = False, call_receipts: list[dict] | None = None,
                   probe_fn=probe_models) -> dict:
    """Structured capability registry. call_receipts: recorded real model calls [{model, ok, httpStatus}]."""
    gaps: list[str] = []
    key_present = bool(os.environ.get(KEY_ENV))
    if not key_present:
        gaps.append(f"{KEY_ENV} not present in host environment")
    probe = probe_fn() if live_probe else None
    listed = set(probe["models"]) if probe and probe.get("httpStatus") == 200 else set()
    if live_probe and (not probe or probe.get("httpStatus") != 200):
        gaps.append("live /v1/models probe failed: " + json.dumps(
            {k: (probe or {}).get(k) for k in ("httpStatus", "error")}, ensure_ascii=False))
    receipts = list(call_receipts or []) + recorded_probes()
    called_ok = {r.get("model") for r in receipts if r.get("ok")}
    called_fail = {r.get("model") for r in receipts if r.get("ok") is False}
    models = []
    names = sorted(listed | called_ok | called_fail | {"deepseek-v4.1-flash-1214"})
    for name in names:
        if name in called_ok:
            status, basis = "available", "recorded_real_call_succeeded"
        elif name in called_fail:
            status, basis = "unavailable", "recorded_real_call_failed"
        elif name in listed:
            status, basis = "unverified", "listed_by_v1_models_not_yet_called"
        elif False:
            status, basis = "unavailable", "recorded_real_call_failed"
        else:
            status, basis = "unverified", "previously_used_route_not_probed_now"
        if not key_present:
            status, basis = "unavailable", "key_env_missing"
        models.append({"id": name, "kind": "model", "model_family": model_family(name), "status": status,
                       "statusBasis": basis, "route": API_BASE, "funding": "user_authorized_test",
                       "cost_basis": "unknown", "cost_usd": None})
    ex = _executor_probe()
    from .codex_exec import CODEX_BIN, codex_version
    cv = codex_version()
    codex_ok = [r for r in receipts if r.get("executor") == "codex-cli" and r.get("ok")]
    codex = {"id": "codex-cli", "kind": "mature_external_agent_cli", "path": str(CODEX_BIN),
             "installed": CODEX_BIN.is_file(), "version": cv,
             "status": "available" if codex_ok else ("unverified" if cv else "unavailable"),
             "statusBasis": "recorded_real_run_succeeded" if codex_ok else "installed_not_yet_verified_by_real_run",
             "wireApi": "responses", "note": "runs non-interactively via codex exec; web_search disabled"}
    if ex["executor"]["status"] != "available":
        gaps.append("mini-swe-agent executor unavailable")
    if ex["sandbox"]["status"] != "available":
        gaps.append("bubblewrap sandbox unavailable")
    fams = sorted({m["model_family"] for m in models if m["status"] in ("available", "unverified")})
    if len([f for f in fams if f != "unknown"]) < 2:
        gaps.append("fewer than two model families observed; cross_family review not possible")
    ws = authorized_workspaces()
    if not ws:
        gaps.append("no authorized workspace configured (STAGE_G_AUTHORIZED_WORKSPACES); POST runs refused")
    bots = {"id": "grok-bot-agents", "kind": "bot", "status": "unavailable",
            "reason": "no authorized programmatic Bot execution interface is wired into this host"}
    gaps.append("external Bot executors not wired: seats execute via mini-swe-agent or codex-cli")
    verified_fams = sorted({m["model_family"] for m in models if m["status"] == "available"})
    if len(verified_fams) < 2:
        gaps.append("fewer than two model families verified by real calls: " + json.dumps(verified_fams))
    return {
        "contract": "stage-g.capability-registry/1",
        "generatedAt": int(time.time()),
        "liveProbe": ({k: probe.get(k) for k in ("endpoint", "httpStatus", "error", "keyEnvPresent")}
                      | {"listedCount": len(listed)}) if probe else None,
        "models": models,
        "modelFamiliesObserved": fams, "modelFamiliesVerifiedCallable": verified_fams,
        "executors": [ex["executor"] | {"kind": "mature_executor"}, codex],
        "sandboxes": [ex["sandbox"]],
        "bots": [bots],
        "workspaceBoundaries": {"authorizedWorkspaces": ws, "sandboxNetwork": "none (bwrap --unshare-all)",
                                "sandboxWritable": "isolated candidate copy only"},
        "missing_gaps": gaps,
        "executorModelTelemetry": executor_model_telemetry(),
    }


def admitted_models(registry: dict) -> set[str]:
    return {m["id"] for m in registry.get("models", []) if m.get("status") in ("available", "unverified")}

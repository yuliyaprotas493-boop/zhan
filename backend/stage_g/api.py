"""Stage G same-origin API handlers (mounted by backend/orca/stage_e_mount.py).

GET handlers only read files. POST /api/stage-g/orgs starts a real run in a background thread and is only
accepted for workspaces listed in STAGE_G_AUTHORIZED_WORKSPACES. Auth is the goal_web owner key / session
cookie with the same loopback + same-origin rules as stage-f.backend-contract/1.
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

from .registry import authorized_workspaces, build_registry

PREFIX = "/api/stage-g"
ID_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_RUNNING: dict[str, threading.Thread] = {}


def is_stage_g(path: str) -> bool:
    return path == PREFIX or path.startswith(PREFIX + "/")


def data_root(server) -> Path:
    import mobile_goal as mobile
    cfg = mobile.wake.read_config(server.config)
    # Do not create the directory here: GET handlers must not write.
    return Path(cfg["dataDir"]) / "stage-g"


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _org_summary(doc: dict) -> dict:
    plans = doc.get("plans") or []
    return {"orgId": doc.get("orgId"), "arm": doc.get("arm"), "status": doc.get("status"),
            "passed": doc.get("passed"), "goal": (doc.get("goal") or "")[:300],
            "modes": [((p.get("admission") or {}).get("plan") or p.get("plan") or {}).get("mode") for p in plans],
            "seatCount": len(doc.get("seats") or []), "reorganizations": len(doc.get("reorganizations") or []),
            "candidateRevision": doc.get("candidateRevision"), "wallSec": doc.get("wallSec"),
            "updatedAt": doc.get("updatedAt")}


def list_orgs(root: Path) -> list[dict]:
    out = []
    for d in sorted(Path(root).iterdir()) if Path(root).is_dir() else []:
        doc = _read(d / "org.json") if d.is_dir() else None
        if isinstance(doc, dict):
            out.append(_org_summary(doc))
    return out


def org_detail(root: Path, org_id: str):
    if not org_id or len(org_id) > 64 or ".." in org_id or "/" in org_id or "\\" in org_id or not ID_RX.match(org_id):
        return 400, {"error": "invalid orgId"}
    doc = _read(Path(root) / org_id / "org.json")
    if not isinstance(doc, dict):
        if org_id in _RUNNING:
            return 200, {"orgId": org_id, "status": "running"}
        return 404, {"error": "organization not found"}
    view = dict(doc)
    view["artifacts"] = [{k: a.get(k) for k in ("name", "sha256", "bytes", "producerSeat", "kind", "at",
                                                 "provenance", "preview", "previewTruncated")}
                         for a in doc.get("artifacts") or []]
    if org_id in _RUNNING and _RUNNING[org_id].is_alive():
        view["threadAlive"] = True
    return 200, view


def benchmarks(root: Path) -> dict:
    doc = _read(Path(root) / "benchmarks" / "benchmark-real-comparison.json")
    if not isinstance(doc, dict):
        doc = _read(Path(__file__).resolve().parents[2] / "docs" / "stage-g" / "evidence"
                    / "benchmark-real-comparison.json")
    if not isinstance(doc, dict):
        return {"contract": "stage-g.benchmark/1", "recorded": False, "comparisons": [],
                "note": "no real benchmark has been recorded yet"}
    return doc | {"recorded": True}


def _authorized(source: Path) -> bool:
    src = source.resolve()
    for w in authorized_workspaces():
        wp = Path(w)
        if src == wp or wp in src.parents:
            return True
    return False


def start_org(root: Path, body: dict):
    goal = str(body.get("goal") or "").strip()
    source = Path(str(body.get("sourceDir") or ""))
    if not goal or not source.is_dir():
        return 400, {"error": "goal and existing sourceDir required"}
    if not _authorized(source):
        return 403, {"error": "sourceDir is not an authorized workspace"}
    org_id = body.get("orgId") or ""
    if org_id and (not isinstance(org_id, str) or not ID_RX.match(org_id) or ".." in org_id):
        return 400, {"error": "invalid orgId"}
    org_id = str(org_id)
    if org_id and (Path(root) / org_id).exists():
        return 409, {"error": "orgId already exists"}
    arm = body.get("arm", "genorg")
    if arm not in ("genorg", "solo"):
        return 400, {"error": "arm must be genorg or solo"}
    if not isinstance(body.get("reviewRequired", False), bool):
        return 400, {"error": "reviewRequired must be boolean"}
    checks = body.get("acceptanceChecks") or []
    if not isinstance(checks, list) or not all(isinstance(c, dict) and isinstance(c.get("command"), str)
                                               and isinstance(c.get("id"), str) for c in checks):
        return 400, {"error": "acceptanceChecks must be a list of {id, command}"}
    try:
        max_steps = int(body.get("maxSteps", 16))
        max_tokens = int(body.get("maxTotalTokens", 250000))
        max_reorg = int(body.get("maxReorganizations") if body.get("maxReorganizations") is not None else 1)
    except (TypeError, ValueError):
        return 400, {"error": "maxSteps, maxTotalTokens and maxReorganizations must be integers"}
    if max_tokens < 1 or max_steps < 1 or max_reorg < 0:
        return 400, {"error": "invalid budget"}
    spec = {"reviewRequired": body.get("reviewRequired", False), "goal": goal, "sourceDir": str(source.resolve()), "arm": arm, "acceptanceChecks": checks,
            "maxSteps": max(1, min(max_steps, 22)),
            "maxTotalTokens": min(max_tokens, 300000),
            "maxReorganizations": max(0, min(max_reorg, 2))}
    for k in ("plannerModel", "soloModel"):
        if isinstance(body.get(k), str):
            spec[k] = body[k]
    if org_id:
        spec["orgId"] = org_id
    Path(root).mkdir(parents=True, exist_ok=True)
    from .org_runner import OrgRun
    run = OrgRun(Path(root), spec)
    run.state["status"] = "running"
    run.save()

    def work():
        try:
            run.execute()
        except Exception as e:  # noqa: BLE001
            run.state["status"] = "error"
            run.state["errors"].append(type(e).__name__)
            run.save()
        finally:
            _RUNNING.pop(run.org_id, None)

    t = threading.Thread(target=work, daemon=True, name="stage-g-" + run.org_id)
    _RUNNING[run.org_id] = t
    t.start()
    return 202, {"orgId": run.org_id, "status": "running"}


def get(root: Path, path: str, query: dict | None = None):
    if path == PREFIX + "/capabilities":
        live = (query or {}).get("live", ["1"])[0] != "0"
        return 200, build_registry(live_probe=live), "json"
    if path == PREFIX + "/orgs":
        return 200, {"orgs": list_orgs(root)}, "json"
    if path == PREFIX + "/benchmarks":
        return 200, benchmarks(root), "json"
    parts = path.strip("/").split("/")
    if len(parts) == 4 and parts[:3] == ["api", "stage-g", "orgs"]:
        code, body = org_detail(root, parts[3])
        return code, body, "json"
    return 404, {"error": "not found"}, "json"


def post(root: Path, path: str, body: dict):
    if path == PREFIX + "/orgs":
        code, payload = start_org(root, body)
        return code, payload, "json"
    return 404, {"error": "not found"}, "json"

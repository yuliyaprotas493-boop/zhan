"""Stage E 统一路由实现（goal_web 挂载与 python3 -m stage_e.server 共用同一套实现）。

只做路径分发与业务调用，不做鉴权：鉴权由宿主（goal_web 的 owner key / 独立服务的 token）负责。
返回 (status, body, content_type)；body 为 dict 或 bytes。
"""
from __future__ import annotations

from . import control, handoff

PREFIX = "/api/stage-e"


def current_view(headers, wb):
    """An optional optimistic precondition, never a replacement for authorization."""
    view = headers.get("X-Zhan-Discussion-View")
    return view is None or (getattr(getattr(wb, "project_host", None), "personal_space", False) is True
                            and view == wb.session)


def is_stage_e(path: str) -> bool:
    return path == PREFIX or path.startswith(PREFIX + "/")


def health(wb, static_built: bool) -> dict:
    return {"ok": True, "service": "stage-e-workbench", "session": wb.session, "staticBuilt": static_built,
            "host": getattr(wb, "host", "stage_e.server")}


def get(wb, path: str, static_built: bool = False, query=None):
    if path == PREFIX + "/health":
        return 200, health(wb, static_built), "json"
    if path == PREFIX + "/integration":
        # Authenticated read-only projection. No imports of worker code on GET.
        assembly = getattr(wb, "batch2", None)
        if hasattr(wb, "batch2_snapshot"):
            return 200, wb.batch2_snapshot, "json"
        if assembly is None:
            return 200, {"ports": {}, "liveDispatch": False, "state": "not_configured"}, "json"
        return 200, assembly.snapshot(), "json"
    if getattr(wb, "project_host", None) is not None:
        from .project_routes import dispatch
        if path == PREFIX + "/project-shelf/follow-ups" and query:
            if query != {"view": ["progress"]}:
                return 400, {"error": "unsupported progress view"}, "json"
            return dispatch(wb.project_host, path, progress=True)
        return dispatch(wb.project_host, path)
    if path == PREFIX + "/workspaces":
        return 200, {"workspaces": wb.list_goals(), "session": wb.session}, "json"
    parts = path.strip("/").split("/")
    if len(parts) >= 4 and parts[:3] == ["api", "stage-e", "workspaces"]:
        gid = parts[3]
        try:
            if len(parts) == 4:
                return 200, wb.view(gid), "json"
            if len(parts) == 5 and parts[4] == "verify":
                from .orchestrator import read_json
                m = wb.meta(gid)
                saved = read_json(wb.gdir(gid) / "verification-report.json", {}) or {}
                if saved.get("verifiedCapsule") and saved["verifiedCapsule"] == (m.get("capsule") or {}).get("integrity"):
                    current = wb.view(gid)
                    if not current["integrity_passed"]:
                        return 200, {"verdict": "INCOMPLETE", "reason": "reverification_required"}, "json"
                    return 200, saved, "json"
                return 200, {"verdict": "PENDING", "reason": "explicit_verification_required"}, "json"
            if len(parts) == 5 and parts[4] == "reconcile-audit":
                f = wb.gdir(gid) / "reconcile-audit.jsonl"
                return 200, (f.read_bytes() if f.is_file() else b""), "text/plain; charset=utf-8"
            if len(parts) == 5 and parts[4] == "brief":
                f = wb.gdir(gid) / "handoff-brief.md"
                return 200, (f.read_bytes() if f.is_file() else b""), "text/plain; charset=utf-8"
        except KeyError:
            return 404, {"error": "workspace not found"}, "json"
    return 404, {"error": "not found"}, "json"


def post(wb, path: str, body: dict):
    if getattr(wb, "project_host", None) is not None:
        from .project_routes import dispatch
        return dispatch(wb.project_host, path, body)
    if "projectPlanRef" in body:
        return 409, {"error": "project host not configured"}, "json"
    try:
        if path == PREFIX + "/goals":
            from .request_identity import submit
            return 200, submit(wb, body), "json"
        parts = path.strip("/").split("/")
        if len(parts) == 5 and parts[:3] == ["api", "stage-e", "workspaces"]:
            gid, op = parts[3], parts[4]
            from .request_identity import command
            with command(wb, gid):
                wb.meta(gid)
                if op == "handoff":
                    return 200, handoff.cold_handoff(wb, gid), "json"
                if op == "verify":
                    return 200, handoff.independent_verify(wb, gid), "json"
                if op == "action":
                    return action(wb, gid, body)
                if op == "authority":
                    from .authority import bind
                    cfg = getattr(wb, "authority_config", None)
                    if not cfg:
                        return 409, {"error": "authority binding requires the goal_web host"}, "json"
                    snap = bind(wb, gid, str(body.get("dGoalId", "")), cfg)
                    return 200, {"bound": True, "authority": snap, "view": wb.view(gid)}, "json"
                if op == "reconcile":
                    from .reconcile import reconcile_unit
                    return 200, reconcile_unit(wb, gid, str(body.get("unitId", "")), str(body.get("outcome", "")),
                                               str(body.get("evidence", ""))), "json"
        return 404, {"error": "not found"}, "json"
    except KeyError:
        return 404, {"error": "workspace not found"}, "json"
    except ValueError as e:
        return 409, {"error": str(e)}, "json"
    except Exception as e:  # noqa: BLE001
        return 500, {"error": type(e).__name__ + ": " + str(e)[:300]}, "json"


def action(wb, gid: str, body: dict):
    a = body.get("action")
    if a == "pause":
        return 200, control.pause(wb, gid), "json"
    if a == "authority_sync":
        return 200, control.sync_authority(wb, gid), "json"
    if a == "resume":
        return 200, control.resume_goal(wb, gid), "json"
    if a in ("approve", "reject", "answer"):
        verdict = {"approve": "approved", "reject": "rejected", "answer": "answered"}[a]
        return 200, control.decide(wb, gid, str(body.get("decisionId", "")), verdict, body.get("text")), "json"
    if a == "replan":
        r = control.replan(wb, gid, body.get("text"), body.get("proposal"))
        return (200 if r["ok"] else 409), r, "json"
    return 400, {"error": "unknown action"}, "json"

"""Stage E · 规划与界面声明的来源选择：已授权模型优先，否则如实回退本地确定性生成并记录原因。

记录字段 provenance：
- origin: "model"（真实模型线路）| "protocol_test_harness"（仅协议契约测试桩，不是模型）| "local_deterministic"
- fallbackReason: 回退原因（未配置线路、付费线路未授权、$0 规则、超时、校验失败等）
"""
from __future__ import annotations

import json

from .model_config import resolve_route
from .model_bridge import ModelError, declare_with_model, plan_with_model
from .planner import local_planner


def plan_goal(wb, text: str, gid: str) -> tuple[dict, str, dict]:
    route, diag = resolve_route()
    if route is None:
        planned = local_planner(text, gid)
        return planned, "local-generative-planner", {"origin": "local_deterministic", "fallbackReason": diag["reason"],
                                                     "checked": diag["checked"]}
    try:
        planned = plan_with_model(text, gid, route, wb.gdir(gid) / "files")
        trace = planned.pop("modelTrace")
        planned["modelCalls"] = planned.pop("modelCalls", [])
        return planned, "model:" + str(trace["model"]), trace
    except ModelError as e:
        planned = local_planner(text, gid)
        tr = getattr(e, "trace", None)
        return planned, "local-generative-planner", {"origin": "local_deterministic", "fallbackReason": str(e),
                                                     "route": route["id"], "model": route["model"],
                                                     "funding": route["funding"], "modelTrace": tr,
                                                     "modelCalls": getattr(e, "calls", [])}
    except Exception as e:  # noqa: BLE001
        planned = local_planner(text, gid)
        return planned, "local-generative-planner", {"origin": "local_deterministic",
                                                     "fallbackReason": type(e).__name__ + ": " + str(e)[:200]}


def declaration_for(wb, gid: str, view: dict, fallback: dict, actions: list[str], persist: bool = True) -> tuple[dict, dict]:
    """界面声明优先来自同一份工作语义里的 ui 意图（零额外模型调用）。

    只有出现新信息时才追加模型调用：ui 意图未通过同源校验（校验错误回传纠错），或执行出现失败/阻断/
    结果不明、用户改口（generation 变化）而同一份语义里的界面不再覆盖现场。刷新与状态推进不触发调用。
    """
    route, diag = resolve_route()
    m = wb.meta(gid)
    if route is None:
        intent = m.get("uiIntent")
        if intent:
            got = _use_intent(wb, gid, m, view, intent, actions, None, persist=persist)
            if got:
                return got
        return fallback, {"origin": "local_deterministic", "fallbackReason": diag["reason"]}
    cache = wb.gdir(gid) / "model-declaration.json"
    if not persist:  # GET: only reuse what is already saved; never call a model or write cache/meta
        return _read_only_declaration(wb, gid, m, view, fallback, actions, route, cache)
    from .model_bridge import missing_required_actions
    trigger = _new_information(m)
    if trigger == "execution_blocked" and any(r.get("repairSkipped") == "sandbox_unavailable" for r in m.get("log", [])):
        return fallback, {"origin": "local_deterministic", "fallbackReason": "sandbox_unavailable"}
    try:
        cached = json.loads(cache.read_text("utf-8"))
        if cached.get("route") == route["id"] and cached.get("trigger") == trigger                 and not missing_required_actions(cached["declaration"], actions):
            return cached["declaration"], dict(cached["provenance"], cached=True)
    except (OSError, ValueError, KeyError):
        pass
    intent = m.get("uiIntent")
    intent_invalid = False
    # 修复成功或目标修订后，同一份语义里的界面意图若仍通过同源校验（绑定的是当前事实），就不为画界面再调用模型
    if intent and (trigger is None or trigger in ("repaired_after_failure", "goal_revised")):
        got = _use_intent(wb, gid, m, view, intent, actions, route)
        intent_invalid = got is None
        if got:
            cache.write_text(json.dumps({"route": route["id"], "trigger": None, "declaration": got[0],
                                         "provenance": got[1]}, ensure_ascii=False), "utf-8")
            return got
    if m.get("executionMode") == "environment":
        prov = {"origin": "local_deterministic", "source": "environment_state_projection",
                "extraModelCalls": 0, "route": route["id"], "sameSemanticsUi": False}
        cache.write_text(json.dumps({"route": route["id"], "trigger": trigger, "declaration": fallback,
                                     "provenance": prov}, ensure_ascii=False), "utf-8")
        return fallback, prov
    if (m.get("provenance") or {}).get("origin") in ("model", "protocol_test_harness") and trigger is None and not intent_invalid:
        prov = {"origin": "local_deterministic", "fallbackReason": "ui_not_in_work_semantics_no_extra_call",
                "sameSemanticsUi": False}
        cache.write_text(json.dumps({"route": route["id"], "trigger": None, "declaration": fallback,
                                     "provenance": prov}, ensure_ascii=False), "utf-8")
        return fallback, prov
    try:
        r = declare_with_model(view, actions, route)
        prov = dict(r["trace"], rejections=r["rejections"], extraCallReason=trigger or ("ui_intent_rejected" if intent_invalid else "no_model_ui_intent"))
        cache.write_text(json.dumps({"route": route["id"], "trigger": trigger, "declaration": r["declaration"],
                                     "provenance": prov}, ensure_ascii=False), "utf-8")
        _note_calls(wb, gid, r.get("calls", []))
        return r["declaration"], prov
    except ModelError as e:
        prov = {"origin": "local_deterministic", "fallbackReason": str(e), "route": route["id"],
                "rejections": getattr(e, "rejections", [])}
        calls = getattr(e, "calls", [])
        prov["modelCalls"] = len(calls)
        cache.write_text(json.dumps({"route": route["id"], "trigger": trigger, "declaration": fallback,
                                     "provenance": prov}, ensure_ascii=False), "utf-8")
        _note_calls(wb, gid, calls)
        return fallback, prov


def _new_information(m: dict) -> str | None:
    if m.get("status") in ("blocked", "needs_reconcile", "rejected"):
        return "execution_" + str(m.get("status"))
    if int(m.get("generation") or 1) > 1 or m.get("authorityRevisions"):
        return "goal_revised"
    if m.get("repairs"):
        return "repaired_after_failure"
    return None


def _use_intent(wb, gid, m, view, intent, actions, route, persist: bool = True):
    from .model_bridge import missing_required_actions, origin_label, validate_declaration
    from .work_semantics import attach_host_controls
    decl = json.loads(json.dumps(intent, ensure_ascii=False))
    missing = missing_required_actions(decl, actions)
    if missing:
        decl = attach_host_controls(decl, view, missing)
        missing = missing_required_actions(decl, actions)
    from .work_semantics import normalize_repeat_item_refs
    decl, fixed = normalize_repeat_item_refs(decl)
    verdict = validate_declaration(decl, actions, view)
    if not verdict.get("ok") or missing:
        if persist:
            try:
                mm = wb.meta(gid)
                mm.setdefault("log", []).append({"uiIntentRejected": (verdict.get("issues") or missing)[:4]})
                wb.save(mm)
            except (KeyError, OSError):
                pass
        return None
    origin = origin_label(route) if route else (m.get("provenance") or {}).get("origin", "model")
    prov = {"origin": origin, "source": "same_work_semantics", "extraModelCalls": 0,
            "route": (route or {}).get("id"), "model": (m.get("provenance") or {}).get("model"),
            "repeatItemRefsNormalized": fixed}
    return decl, prov


def _note_calls(wb, gid: str, calls: list) -> None:
    if not calls:
        return
    try:
        m = wb.meta(gid)
        m.setdefault("modelCalls", []).extend(calls)
        wb.save(m)
    except (KeyError, OSError):
        pass


def _read_only_declaration(wb, gid, m, view, fallback, actions, route, cache):
    """Read-only declaration choice for GET views: saved model declaration or saved ui intent if still valid,
    otherwise the deterministic fallback computed in memory. No model calls, no writes."""
    from .model_bridge import missing_required_actions
    trigger = _new_information(m)
    if route is not None:
        try:
            cached = json.loads(cache.read_text("utf-8"))
            if cached.get("route") == route["id"] and cached.get("trigger") == trigger                     and not missing_required_actions(cached["declaration"], actions):
                return cached["declaration"], dict(cached["provenance"], cached=True)
        except (OSError, ValueError, KeyError):
            pass
    intent = m.get("uiIntent")
    if intent and (route is None or trigger is None or trigger in ("repaired_after_failure", "goal_revised")):
        got = _use_intent(wb, gid, m, view, intent, actions, route, persist=False)
        if got:
            return got
    return fallback, {"origin": "local_deterministic", "fallbackReason": "read_only_view_no_saved_declaration"}

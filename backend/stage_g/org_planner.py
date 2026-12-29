"""Stage G model-driven dynamic organization and reorganization, with host admission.

The model decides solo vs team, seat count, roles, models, dependencies and budget shares.
The host only validates the proposal against authority bounds: known models, allowed workspace
scope, no network, no expanded authority, budget shares within the unified cap, acyclic deps.
"""
from __future__ import annotations

import json
import re

from .registry import admitted_models, model_family

SEAT_ID_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")
MAX_SEATS = 6  # host safety bound on concurrent temporary seats, not a preset organization size
ALLOWED_SCOPE_PREFIXES = ("candidate", "artifacts", "handoff")

SCHEMA_TEXT = """Return ONLY one JSON object:
{
 "mode": "solo" | "team",
 "rationale": "why this organization fits the goal and budget",
 "seats": [
   {"seat_id": "short-id", "role": "...", "responsibility": "...",
    "model": "one model id from the capability registry",
    "workspace_scope": ["candidate"],
    "depends_on": ["seat_id", ...],
    "handoff_contract": "what this seat must hand to dependents",
    "executor": "mini-swe-agent" | "codex-cli",
    "budget_share": 0.0-1.0}
 ],
 "reviewer": {"model": "model id", "rationale": "..."} | null
}
Rules: mode "solo" means exactly one working seat; "team" means two or more. Seat count is your decision.
Do not invent models. budget_share values across seats must sum to <= 1. depends_on may only name seats
in this proposal and must not form a cycle. workspace_scope entries must be within candidate/, artifacts/,
handoff/. No network access is available to seats.
executor: mini-swe-agent (bash loop in bwrap) or codex-cli (external Codex agent). Prefer models whose
registry status is "available" (verified by a real call). You may assign different model families to
different seats. The reviewer should use a model family different from every working seat when the
registry has a verified model of another family."""


def extract_json(text: str | None) -> dict | None:
    if not isinstance(text, str):
        return None
    s = text.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", s)
    try:
        doc = json.loads(s)
        return doc if isinstance(doc, dict) else None
    except ValueError:
        a, b = s.find("{"), s.rfind("}")
        if a >= 0 and b > a:
            try:
                doc = json.loads(s[a:b + 1])
                return doc if isinstance(doc, dict) else None
            except ValueError:
                return None
    return None


def _cycle(seats: dict[str, list[str]]) -> bool:
    state: dict[str, int] = {}

    def visit(n):
        state[n] = 1
        for d in seats.get(n, []):
            if state.get(d) == 1 or (state.get(d) is None and visit(d)):
                return True
        state[n] = 2
        return False
    return any(state.get(n) is None and visit(n) for n in seats)


def available_executors(registry: dict) -> set[str]:
    ex = {e["id"] for e in registry.get("executors", []) if e.get("status") in ("available", "unverified")}
    return ex | {"mini-swe-agent"}


def validate_plan(plan: dict | None, registry: dict, budget: dict) -> dict:
    """Host admission. Returns {ok, errors, plan(normalized)}."""
    errors: list[str] = []
    if not isinstance(plan, dict):
        return {"ok": False, "errors": ["plan_not_json_object"], "plan": None}
    mode = plan.get("mode")
    if mode not in ("solo", "team"):
        errors.append("mode_must_be_solo_or_team")
    seats = plan.get("seats")
    if not isinstance(seats, list) or not seats:
        return {"ok": False, "errors": errors + ["seats_missing"], "plan": None}
    if len(seats) > MAX_SEATS:
        errors.append(f"seat_count_exceeds_host_bound:{len(seats)}>{MAX_SEATS}")
    if mode == "solo" and len(seats) != 1:
        errors.append("solo_requires_exactly_one_seat")
    if mode == "team" and len(seats) < 2:
        errors.append("team_requires_two_or_more_seats")
    allowed = admitted_models(registry)
    ids, deps, share_sum, norm = set(), {}, 0.0, []
    for i, s in enumerate(seats):
        if not isinstance(s, dict):
            errors.append(f"seat_{i}_not_object")
            continue
        sid = s.get("seat_id")
        if not isinstance(sid, str) or not SEAT_ID_RX.match(sid):
            errors.append(f"seat_{i}_invalid_id")
            continue
        if sid in ids:
            errors.append(f"duplicate_seat_id:{sid}")
        ids.add(sid)
        model = s.get("model")
        if model not in allowed:
            errors.append(f"seat_{sid}_model_not_in_registry:{model}")
        scope = s.get("workspace_scope") or ["candidate"]
        if isinstance(scope, str):
            scope = [scope]
        if not isinstance(scope, list):
            errors.append(f"seat_{sid}_invalid_scope")
            scope = []
        for p in scope:
            q = str(p).strip().strip("/")
            if q.startswith("/") or ".." in q.split("/") or not q.startswith(ALLOWED_SCOPE_PREFIXES):
                errors.append(f"seat_{sid}_scope_outside_authority:{p}")
        if s.get("network") not in (None, False, "none"):
            errors.append(f"seat_{sid}_requests_network")
        share = s.get("budget_share")
        if not isinstance(share, (int, float)) or isinstance(share, bool) or not 0 < float(share) <= 1:
            errors.append(f"seat_{sid}_invalid_budget_share")
            share = 0
        share_sum += float(share)
        d = s.get("depends_on") or []
        if not isinstance(d, list) or not all(isinstance(x, str) for x in d):
            errors.append(f"seat_{sid}_invalid_depends_on")
            d = []
        deps[sid] = d
        executor = s.get("executor") or "mini-swe-agent"
        if executor not in available_executors(registry):
            errors.append(f"seat_{sid}_executor_unavailable:{executor}")
            executor = "mini-swe-agent"
        norm.append({"executor": executor, "seat_id": sid, "role": str(s.get("role") or "")[:200],
                     "responsibility": str(s.get("responsibility") or "")[:2000], "model": model,
                     "model_family": model_family(str(model or "")), "workspace_scope": [str(x) for x in scope],
                     "depends_on": d, "handoff_contract": str(s.get("handoff_contract") or "")[:1000],
                     "budget_share": float(share)})
    for sid, d in deps.items():
        for x in d:
            if x not in ids:
                errors.append(f"seat_{sid}_depends_on_unknown:{x}")
            if x == sid:
                errors.append(f"seat_{sid}_depends_on_self")
    if _cycle({k: [x for x in v if x in ids] for k, v in deps.items()}):
        errors.append("dependency_cycle")
    if share_sum > 1.0001:
        errors.append(f"budget_shares_exceed_unified_cap:{round(share_sum, 4)}")
    reviewer = plan.get("reviewer")
    rev = None
    if isinstance(reviewer, dict) and reviewer.get("model"):
        if reviewer["model"] not in allowed:
            errors.append(f"reviewer_model_not_in_registry:{reviewer['model']}")
        rev = {"model": reviewer["model"], "model_family": model_family(str(reviewer["model"])),
               "rationale": str(reviewer.get("rationale") or "")[:500]}
    elif reviewer not in (None, {}):
        if isinstance(reviewer, str) and reviewer in allowed:
            rev = {"model": reviewer, "model_family": model_family(reviewer), "rationale": ""}
        else:
            errors.append("invalid_reviewer")
    total_tokens = int(budget.get("maxTotalTokens") or 0)
    for s in norm:
        s["token_share"] = int(total_tokens * s["budget_share"])
    return {"ok": not errors, "errors": errors,
            "plan": {"mode": mode, "rationale": str(plan.get("rationale") or "")[:2000], "seats": norm,
                     "reviewer": rev, "budgetShareSum": round(share_sum, 4)}}


def topo_order(seats: list[dict]) -> list[dict]:
    by_id = {s["seat_id"]: s for s in seats}
    done, order = set(), []
    while len(order) < len(seats):
        progressed = False
        for s in seats:
            if s["seat_id"] in done:
                continue
            if all(d in done or d not in by_id for d in s["depends_on"]):
                order.append(s)
                done.add(s["seat_id"])
                progressed = True
        if not progressed:
            order.extend(s for s in seats if s["seat_id"] not in done)
            break
    return order


def _registry_brief(registry: dict) -> list[dict]:
    avail = [{"id": m["id"], "family": m["model_family"], "status": m["status"]}
             for m in registry.get("models", []) if m.get("status") == "available"]
    if avail:
        return avail
    return [{"id": m["id"], "family": m["model_family"], "status": m["status"]}
            for m in registry.get("models", []) if m.get("status") == "unverified"][:20]


class OrgPlanner:
    def __init__(self, budget, registry: dict, planner_model: str):
        self.budget, self.registry, self.model = budget, registry, planner_model

    def _ask(self, role: str, user: str) -> dict:
        res = self.budget.chat(role, self.model, [
            {"role": "system", "content": "You organize AI work seats for a software goal. " + SCHEMA_TEXT},
            {"role": "user", "content": user}], max_tokens=3000)
        plan = extract_json(res.get("content")) if res.get("ok") else None
        return {"call": res, "raw": plan}

    def plan(self, goal: str, project_context: str, budget_caps: dict) -> dict:
        user = json.dumps({"goal": goal, "projectContext": project_context[:12000],
                           "capabilityRegistry": _registry_brief(self.registry),
                           "executorModelTelemetry": self.registry.get("executorModelTelemetry") or [],
                           "executors": [{"id": e.get("id"), "status": e.get("status")}
                                         for e in self.registry.get("executors", [])],
                           "unifiedBudget": budget_caps,
                           "executionNotes": "Each seat runs in an isolated sandbox on the shared candidate copy "
                                             "with a fresh context window (avoiding long-history token bloat). "
                                             "Available executors: codex-cli (native file/shell agent, ~16k prompt "
                                             "tokens/turn overhead, works best with >=100k token share and gpt-5.4-mini "
                                             "or deepseek-v4.1-flash-1214) and mini-swe-agent (lightweight bash loop "
                                             "in bwrap, ~1.5k initial prompt). Use mode=team (2 seats is often optimal "
                                             "within 300k tokens) when a task has distinct modules/contracts/tests; "
                                             "Use executorModelTelemetry: prefer (executor, model) pairs with progressRate near 1 and lower meanSeatWallSec for coding seats; do not assign a pair whose recorded seat runs never changed files when a better pair exists. reserve at least one verified model family EXCLUSIVELY for the reviewer "
                                             "(not used by any worker seat) so independent review is cross_family."},
                          ensure_ascii=False)
        got = self._ask("planner", user)
        verdict = validate_plan(got["raw"], self.registry, budget_caps)
        return {"decision": got["raw"], "admission": verdict, "receipt": got["call"].get("receipt"),
                "error": got["call"].get("error"), "responseModel": got["call"].get("responseModel")}

    def reorganize(self, goal: str, previous_plan: dict, valid_artifacts: list[dict], failure_evidence: dict,
                   remaining_budget: dict) -> dict:
        user = json.dumps({"task": "REORGANIZE after a seat failure, stall or failed acceptance.",
                           "goal": goal, "previousPlan": previous_plan,
                           "preservedValidArtifacts": valid_artifacts[:50],
                           "failureEvidence": failure_evidence,
                           "remainingUnifiedBudget": remaining_budget,
                           "capabilityRegistry": _registry_brief(self.registry),
                           "instruction": "Decide whether to reassign, split, or collapse to solo. Keep valid "
                                          "artifacts; do not redo completed valid work. Use new seat_id values "
                                          "not used before."}, ensure_ascii=False, default=str)
        got = self._ask("reorganization", user)
        verdict = validate_plan(got["raw"], self.registry, {"maxTotalTokens": remaining_budget.get("remainingTokens")})
        return {"decision": got["raw"], "admission": verdict, "receipt": got["call"].get("receipt"),
                "error": got["call"].get("error"), "responseModel": got["call"].get("responseModel")}

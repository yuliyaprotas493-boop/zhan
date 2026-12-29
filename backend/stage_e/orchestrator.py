"""Stage E 集成 · 统一端到端工作台编排器（状态、目标提交、调度与真实执行）。

目标 → 规划器 + genkernel compile（准入、波次）→ genorg 动态工位/属主锁/Rust 席位判定
→ gen-runtime bwrap 真实执行 → 回执回写 genkernel apply 与 genorg 共享板。
用户决定、暂停/恢复、重规划见 control.py；连续性胶囊与冷启动接手见 handoff.py；视图见 views.py。

全部状态落盘在 <workspace>/<goalId>/；内存里不保存任何不可从磁盘重建的事实，
因此新会话只需目录即可接手。结果不明（unknown）的单元绝不自动重放。
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
# GenOrg uses package imports. Its directory would shadow collector/organization.
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from genorg.organization import GenerativeOrganization, OrgError  # noqa: E402

from . import execution  # noqa: E402
from .planner import kernel_request, local_planner, run_kernel  # noqa: E402

RESOURCES = [{"id": "gen-runtime-local", "kind": "local-process", "sourceId": "local", "paid": False,
              "capabilities": ["runtime"], "memoryMb": 160}]
ENVELOPE = {"authoritySeats": ["bing.1", "gong.1", "xing.1", "menxia.1", "li_ritual.1", "zhongshu.1"],
            "allowedActions": ["implement", "research", "build", "verify", "review", "document", "plan"],
            "writeScopes": ["work"], "forbiddenPaths": []}
TERMINAL_STATIONS = ("done", "failed", "revoked", "expired", "handed_off", "rejected")


def write_json(path: Path, obj, *, compact=False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=None if compact else 1), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text("utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


_LEGACY = object()


class Workbench:
    """Inject delegation=Ports(...) for all new V9 goals, including external proposals.

    Omission retains the standalone batch-1 host until public wiring cuts over.
    Passing None explicitly never grants legacy execution. Existing goals always
    recover under the execution mode saved at submission.
    """
    def __init__(self, root: Path, adapter=None, *, member_binding=None, delegation=_LEGACY):
        self.delegation = delegation
        self.member_binding = member_binding
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.adapter = adapter
        self.lock = threading.RLock()
        self.listeners: list = []
        self.session = uuid.uuid4().hex[:8]

    # ------------------------------------------------------------ storage
    def gdir(self, gid: str) -> Path:
        if not gid or "/" in gid or gid.startswith("."):
            raise KeyError(gid)
        return self.root / gid

    def meta(self, gid: str) -> dict:
        m = read_json(self.gdir(gid) / "meta.json")
        if m is None:
            raise KeyError(gid)
        return m

    def save(self, m: dict) -> None:
        m["updatedAt"] = int(time.time())
        write_json(self.gdir(m["goalId"]) / "meta.json", m,
                   compact="coreScope" in (m.get("delegation") or {}))
        from .ledger import sync_goal
        sync_goal(m, host=getattr(self,"project_host",None))  # 共用目标与费用账本

    def org(self, gid: str) -> GenerativeOrganization:
        # Reopening a goal must never restore resources revoked by the host.
        return GenerativeOrganization(self.gdir(gid) / "org")

    def event(self, gid: str, kind: str, **fields) -> None:
        rec = {"at": int(time.time()), "goalId": gid, "kind": kind, "session": self.session, **fields}
        with open(self.gdir(gid) / "events.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        for q in list(self.listeners):
            q(rec)

    def list_goals(self) -> list[dict]:
        from .views import STATUS_LABEL
        out = []
        for d in sorted(self.root.iterdir()):
            m = read_json(d / "meta.json") if d.is_dir() else None
            if m:
                out.append({"id": m["goalId"], "title": m["text"][:80], "status": m["status"],
                            "statusLabel": STATUS_LABEL.get(m["status"], m["status"]), "shape": m["shape"]})
        return out

    def view(self, gid: str) -> dict:
        from .views import build_view
        view = build_view(self, gid, persist=False)
        data = self.meta(gid).get("delegation")
        if data is not None:
            from .org_bridge import projection
            view["delegation"] = projection(data)
        return view

    # ------------------------------------------------------------ goal submission
    def submit(self, text: str, proposal: dict | None = None, d_goal_id: str | None = None,
               execution_mode: str | None = None, seed_files: dict | None = None, max_steps: int | None = None,
               *, _gid: str | None = None, request_id: str | None = None) -> dict:
        if request_id is not None:
            from .request_identity import submit
            body = dict(text=text, proposal=proposal, dGoalId=d_goal_id, executionMode=execution_mode,
                        seedFiles=seed_files, maxSteps=max_steps, requestId=request_id)
            return submit(self, {k: v for k, v in body.items() if v is not None})
        text = (text or "").strip()
        if not text:
            raise ValueError("目标不能为空")
        gid = _gid or "g-" + uuid.uuid4().hex[:10]
        delegated = self.delegation is not _LEGACY or execution_mode == "delegated"
        if delegated and self.member_binding is not None:
            raise ValueError("delegation must enforce its own member authority")
        if (self.gdir(gid) / "meta.json").exists():
            raise ValueError("goal already exists")
        (self.gdir(gid) / "files" / "work" / gid).mkdir(parents=True, exist_ok=True)
        if proposal is not None:
            proposal = json.loads(json.dumps(proposal, ensure_ascii=False).replace("__GOALID__", gid))
            from .model_prompt import normalize_proposal
            normalize_proposal(proposal, gid)  # 外部提案同样补全可省略的语法默认字段（dependsOn 等）
            specs = proposal.get("stations")
            if not isinstance(specs, list) or not specs:
                from .station_plan import derive_stations
                specs = derive_stations(proposal, gid)
            planned = {"shape": "external", "proposal": proposal, "stations": specs,
                       "ui": {"shape": "external", "emphasis": "deliverable"}, "deliverable": ""}
            name = "external-proposal"
        elif self.adapter is not None:
            planned, name = self.adapter(text, gid), "external-adapter"
        elif delegated:
            planned, name = local_planner(text, gid), "local-generative-planner"
        else:
            from .model_config import resolve_route
            _route, _ = resolve_route()
            use_env = (execution_mode == "environment") or (
                execution_mode is None and os.environ.get("STAGE_E_LEGACY_TASK_GRAPH") != "1"
                and bool(_route and not _route.get("protocolTestHarness"))
            )
            if use_env:
                from .env_loop import DEFAULT_MAX_STEPS, run_environment_goal
                return run_environment_goal(self, gid, text, d_goal_id=d_goal_id, seed_files=seed_files,
                                            max_steps=int(max_steps or DEFAULT_MAX_STEPS))
            from .model_select import plan_goal
            planned, name, provenance = plan_goal(self, text, gid)
        m = {"goalId": gid, "text": text, "generation": 1, "shape": planned["shape"], "planner": name,
             "provenance": locals().get("provenance") or {"origin": "external" if proposal is not None or self.adapter is not None else "local_deterministic"},
             "proposal": planned["proposal"], "stationSpecs": planned["stations"], "ui": planned["ui"],
             "deliverable": planned.get("deliverable", ""), "status": "running", "paused": False,
             "workMode": planned.get("workMode"), "contentRefs": planned.get("contentRefs") or [],
             "uiIntent": planned.get("uiIntent"), "uiIntentProvided": bool(planned.get("uiIntentProvided")),
             "modelCalls": planned.get("modelCalls") or (locals().get("provenance") or {}).get("modelCalls", []),
             "decisions": {}, "receipts": {}, "attempts": {}, "kernelPlan": None, "kernelState": None,
             "sessions": [{"session": self.session, "event": "created", "at": int(time.time())}],
             "handoffs": [], "log": [], "createdAt": int(time.time())}
        if self.member_binding is not None:
            m["memberScope"] = self.member_binding.scope.copy()
        if delegated:
            from .station_plan import delegated_layout
            m["executionMode"] = "delegated"
            m["delegation"] = delegated_layout(planned)
            if getattr(self.delegation, "core_scope", None):
                m["delegation"]["coreScope"] = self.delegation.core_scope
            if d_goal_id:
                m["delegation"]["authorityGoal"] = d_goal_id
        req = kernel_request(gid, text, 1, planned["proposal"])
        if delegated and "coreScope" in m["delegation"]:
            req["authority"]["maxParallel"] = self.delegation.parallelism
        write_json(self.gdir(gid) / "kernel-request.json", req)
        _, plan = run_kernel("compile", req)
        write_json(self.gdir(gid) / "kernel-plan.json", plan)
        m["kernelPlan"] = plan
        if plan.get("verdict") != "admitted":
            m["status"] = "rejected"
            self.save(m)
            self.event(gid, "kernel_rejected", verdict=plan.get("verdict"), errors=plan.get("errors"))
            return self.view(gid)
        self.event(gid, "kernel_admitted", waves=len(plan["execution"]["waves"]), digest=plan["structureDigest"])
        org = self.org(gid)
        limits = ({"maxConcurrentStations": self.delegation.parallelism}
                  if delegated and "coreScope" in m["delegation"] else None)
        org.configure(resources=RESOURCES, limits=limits)
        org.set_workspace_root(self.gdir(gid) / "files")
        org.open_goal(gid, 1, ENVELOPE)
        try:
            admitted = apply_stations(self, m, org, planned["stations"], "p-initial")
        except OrgError as exc:
            if not delegated:
                raise
            admitted = {"ok": False, "error": exc.as_dict()}
        if delegated:
            ids = admitted.get("stations") or {}
            keys = {s["key"] for s in planned["stations"]}
            if (not isinstance(ids, dict) or not ids or set(ids) != keys
                    or not all(isinstance(v, str) and v for v in ids.values())
                    or len(set(ids.values())) != len(keys)):
                admitted = {"ok": False, "error": "invalid station mapping"}
            m["delegation"].update(plan=plan["structureDigest"], stations=ids)
        if admitted.get("ok") is not True:
            m["status"] = "blocked"
            m["log"].append({"admissionDenied": admitted.get("reason") or admitted.get("error")})
            self.save(m)
            return self.view(gid)
        self.save(m)
        background = getattr(self, "background_order", None)
        if delegated and not d_goal_id and background and background.matches(m):
            background.accept(m)
            return self.view(gid)
        if d_goal_id:
            from .authority import bind
            cfg = getattr(self, "authority_config", None)
            if not cfg:
                raise ValueError("绑定 D 权威目标需要 goal_web 宿主")
            bind(self, gid, d_goal_id, cfg)
        self.advance(gid)
        if delegated:
            return self.view(gid)
        from .views import build_view
        return build_view(self, gid)

    # ------------------------------------------------------------ kernel state helpers
    def kstatus(self, m) -> dict:
        st = m.get("kernelState")
        if st:
            return {u["id"]: u["status"] for u in st["units"]}
        return {u["id"]: ("done" if u["state"] == "done" else "pending") for u in m["kernelPlan"]["execution"]["units"]}

    def apply_receipts(self, m, receipts) -> dict:
        payload = {"schema": "genkernel.workspace.v1", "plan": m["kernelPlan"], "receipts": receipts}
        if m.get("kernelState"):
            payload["state"] = m["kernelState"]
        _, st = run_kernel("apply", payload)
        if not st.get("accepted"):
            raise RuntimeError("kernel apply rejected: " + json.dumps(st.get("errors"), ensure_ascii=False)[:400])
        m["kernelState"] = st
        write_json(self.gdir(m["goalId"]) / "kernel-state.json", st)
        return st

    @staticmethod
    def unit(m, uid) -> dict:
        return next(u for u in m["proposal"]["units"] if u["id"] == uid)

    # ------------------------------------------------------------ scheduler
    def advance(self, gid: str) -> None:
        with self.lock:
            m = self.meta(gid)
            if m.get("executionMode") == "delegated":
                from .org_bridge import advance_locked
                background = getattr(self, "background_order", None)
                if background and background.matches(m) and m["status"] in ("running", "awaiting_review"):
                    background.validate(m)
                return advance_locked(self, gid)
            if m.get("executionMode") == "environment":
                from .env_loop import resume_environment_goal
                resume_environment_goal(self, gid)
                return
            if m["status"] in ("completed", "blocked", "rejected", "needs_reconcile"):
                return
            org = self.org(gid)
            if m.get("authority"):
                from .authority import gate
                g = gate(self, m, "advance")
                if not g["allowed"]:
                    m["status"] = "paused_by_authority"
                    m["authorityBlock"] = g["reason"]
                    self.event(gid, "authority_blocked", reason=g["reason"])
                    self.save(m)
                    return
                if m["status"] == "paused_by_authority":
                    m["status"] = "running"
                    m.pop("authorityBlock", None)
                    self.event(gid, "authority_released")
            for _ in range(200):
                status = self.kstatus(m)
                if any(v == "unknown" for v in status.values()):
                    m["status"] = "needs_reconcile"
                    break
                if any(v in ("failed", "cancelled") for v in status.values()):
                    m["status"] = "blocked"
                    break
                if any(d["state"] == "pending" for d in m["decisions"].values()):
                    m["status"] = "awaiting_decision"
                    break
                if m["paused"]:
                    m["status"] = "paused"
                    break
                deps = {u["id"]: u["dependsOn"] for u in m["kernelPlan"]["execution"]["units"]}
                ready = [uid for uid, s in status.items() if s == "pending"
                         and all(status.get(d) == "done" for d in deps.get(uid, []))]
                if not ready:
                    if status and all(s == "done" for s in status.values()):
                        complete_finished_stations(self, m, org)
                        m["status"] = "completed"
                        self.event(gid, "goal_completed")
                    else:
                        m["status"] = "blocked"
                    break
                uid = ready[0]
                unit = self.unit(m, uid)
                if m.get("authority"):
                    from .authority import gate
                    g = gate(self, m, "before_unit:" + uid)
                    if not g["allowed"]:
                        m["status"] = "paused_by_authority"
                        m["authorityBlock"] = g["reason"]
                        self.event(gid, "authority_blocked", reason=g["reason"], nextUnit=uid)
                        break
                    from .repair import apply_authority_revision
                    apply_authority_revision(self, m, uid, unit)
                run = unit.get("run") or {}
                if run.get("kind") == "decision":
                    from .control import open_or_settle_decision
                    if open_or_settle_decision(self, m, org, uid, unit):
                        break
                    continue
                if not run_unit(self, m, org, uid, unit):
                    break
                m["status"] = "running"
            self.save(m)
            if m["status"] in ("completed", "blocked", "needs_reconcile"):
                from .handoff import seal
                seal(self, m, m["status"])


def apply_stations(wb: Workbench, m, org, specs, pid) -> dict:
    stations = []
    for s in specs:
        stations.append({"key": s["key"], "responsibility": f"承担目标中「{s['key']}」的工作",
                         "authoritySeat": s["seat"], "actions": s["actions"], "owns": s["owns"],
                         "capabilities": ["runtime"], "memoryMb": 160,
                         **({"reviewOf": s["reviewOf"]} if s.get("reviewOf") else {})})
    r = org.apply_proposal(m["goalId"], {"proposalId": pid, "intentGeneration": m["generation"], "stations": stations},
                           proposer="stage-e-planner")
    wb.event(m["goalId"], "org_proposal_applied", stations=r.get("stations"), duplicate=r.get("duplicate", False))
    return r


def station_for(wb: Workbench, m, org, unit) -> str:
    from .station_plan import station_key_for_unit
    key = station_key_for_unit(m["proposal"], unit)
    snap = org.snapshot(m["goalId"])["stations"]
    live = [s for s in snap if s["key"] == key and s["state"] not in TERMINAL_STATIONS]
    if live:
        return live[-1]["id"]
    spec = next((s for s in m["stationSpecs"] if s["key"] == key), None) or \
        {"key": key, "seat": "gong.1", "actions": ["build"], "owns": [f"work/{m['goalId']}"]}
    apply_stations(wb, m, org, [spec], f"p-reopen-{key}-{len(snap)}-{uuid.uuid4().hex[:4]}")
    reopened = [s for s in org.snapshot(m["goalId"])["stations"] if s["key"] == key and s["state"] not in TERMINAL_STATIONS]
    return reopened[-1]["id"] if reopened else ""


def activate(org, sid) -> bool:
    st = None
    for s in org.snapshot()["stations"]:
        if s["id"] == sid:
            st = s
    if st and st.get("staleIntent"):
        return False
    if st and st["state"] in ("proposed", "waiting"):
        result = org.activate(sid)
        return result.get("ok") is True and result.get("station") == sid and result.get("state") == "active"
    return bool(st and st["state"] == "active")


def run_unit(wb: Workbench, m, org, uid, unit) -> bool:
    from .handoff import seal
    gid = m["goalId"]
    run = unit["run"]
    sid = station_for(wb, m, org, unit)
    if not sid or not activate(org, sid):
        m["log"].append({"unit": uid, "error": "station not activatable"})
        m["status"] = "blocked"
        return False
    for rel in run.get("outputs", []):
        chk = org.check_write(sid, rel)
        if not chk.get("ok"):
            wb.apply_receipts(m, [{"unitId": uid, "outcome": "started"}, {"unitId": uid, "outcome": "failed"}])
            org.fail(sid, "ownership: " + str(chk.get("reason")))
            m["log"].append({"unit": uid, "ownershipDenied": chk})
            wb.event(gid, "ownership_denied", unitId=uid, detail=chk)
            m["status"] = "blocked"
            return False
    attempt = m["attempts"].get(uid, 0) + 1
    m["attempts"][uid] = attempt
    inv = f"{gid}.{uid}.a{attempt}"
    wb.apply_receipts(m, [{"unitId": uid, "outcome": "started"}])
    wb.save(m)  # 崩溃时该单元停在 running → 接手时按 unknown 处理，不重放
    from .request_identity import invoke_bound
    receipt = invoke_bound(wb, m, uid, inv, run)
    summ = execution.summarize(receipt)
    summ.update({"performedBy": unit.get("participant"), "actionLabel": unit.get("purpose"),
                 "unitId": uid, "station": sid, "attempt": attempt})
    m["receipts"][uid] = summ
    if receipt.get("status") == "unknown":
        m["status"] = "needs_reconcile"
        wb.apply_receipts(m, [{"unitId": uid, "outcome": "unknown"}])
        org.fail(sid, "runtime outcome unknown", result_known=False)
        wb.event(gid, "unit_unknown", unitId=uid)
        return False
    if receipt.get("status") != "succeeded" or len(summ["artifacts"]) != len(run.get("outputs", [])):
        wb.apply_receipts(m, [{"unitId": uid, "outcome": "failed"}])
        from .repair import try_repair
        if try_repair(wb, m, uid, unit, summ):
            complete_finished_stations(wb, m, org)
            seal(wb, m, "unit-repaired:" + uid)
            return True
        if wb.kstatus(m).get(uid) == "unknown":
            m["status"] = "needs_reconcile"
            return False
        org.fail(sid, f"runtime {receipt.get('status')}")
        wb.event(gid, "unit_failed", unitId=uid, status=receipt.get("status"))
        m["status"] = "blocked"
        return False
    wb.apply_receipts(m, [{"unitId": uid, "outcome": "done", "artifactRefs": [a["path"] for a in summ["artifacts"]],
                           "actualCostMicros": 0}])
    for a in summ["artifacts"]:
        try:
            org.post(sid, "artifact", f"{uid} 产出 {a['path']} sha256={a['sha256'][:16]}", path=a["path"])
        except OrgError as e:
            m["log"].append({"unit": uid, "boardError": e.as_dict()})
    wb.event(gid, "unit_done", unitId=uid, invocationId=inv, sandbox=summ.get("sandbox"),
             peakTreeRssKb=summ.get("peakTreeRssKb"), durationMs=summ.get("durationMs"))
    complete_finished_stations(wb, m, org)
    seal(wb, m, "unit-done:" + uid)
    return True


def complete_finished_stations(wb: Workbench, m, org) -> None:
    status = wb.kstatus(m)
    for s in org.snapshot(m["goalId"])["stations"]:
        if s["state"] != "active":
            continue
        from .station_plan import station_key_for_unit
        units = [u["id"] for u in m["proposal"]["units"] if station_key_for_unit(m["proposal"], u) == s["key"]]
        if not units or not all(status.get(u) == "done" for u in units):
            continue
        arts = [{"path": a["path"]} for u in units for a in m["receipts"].get(u, {}).get("artifacts", [])]
        arts += [{"path": d["artifact"]} for d in m["decisions"].values()
                 if d["state"] != "pending" and d["unitId"] in units and d.get("artifact")]
        try:
            result = org.complete(s["id"], result="units done", artifacts=arts)
            if m.get("executionMode") == "delegated" and (
                    result.get("ok") is not True or result.get("station") != s["id"] or result.get("state") != "done"):
                raise ValueError("station completion refused")
            wb.event(m["goalId"], "station_completed", station=s["id"], key=s["key"])
        except OrgError as e:
            if m.get("executionMode") == "delegated":
                raise
            m["log"].append({"station": s["id"], "completeError": e.as_dict()})

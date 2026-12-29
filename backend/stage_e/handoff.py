"""Stage E 集成 · 连续性：第 5 路胶囊封存、冷启动接手（resume 验真、零漂移核对）与独立核验。"""
from __future__ import annotations

import json
import logging
import subprocess
import sys
import time
from pathlib import Path

from stage_e.continuity import capsule as cap_mod
from stage_e.continuity import resume as resume_mod
from stage_e.continuity import verify as verify_mod

from . import execution
from .orchestrator import Workbench, read_json, write_json
from .planner import REPO, sha256_file

STEP_MAP = {"pending": "pending", "running": "running", "done": "done", "failed": "failed",
            "unknown": "unknown", "cancelled": "blocked"}


def _sources(wb: Workbench, gid: str) -> list[dict]:
    g = wb.gdir(gid)
    out = []
    for kind, rel in (("kernel-state", "kernel-state.json"), ("kernel-plan", "kernel-plan.json"),
                      ("organization", "org/organization-state.json"), ("meta", "meta.json")):
        p = g / rel
        if p.is_file():
            out.append({"kind": kind, "ref": rel, "sha256": sha256_file(p)})
    return out


def seal(wb: Workbench, m: dict, reason: str) -> dict | None:
    gid = m["goalId"]
    g = wb.gdir(gid)
    root = g / "continuity"
    status = wb.kstatus(m) if m.get("kernelPlan", {}) and m["kernelPlan"].get("execution") else {}
    deps = {u["id"]: u["dependsOn"] for u in (m.get("kernelPlan") or {}).get("execution", {}).get("units", [])}
    c = cap_mod.new_capsule(gid, goal={"text": m["text"], "intent_generation": m["generation"],
                                       "acceptance": ["交付物真实落盘、内容忠实于目标原文"],
                                       "boundaries": ["仅本机零费用能力", "bwrap 沙箱", "不改 main 与 D 阶段"]},
                            producer={"session": wb.session, "model": m["planner"], "track": "stage-e-integration"})
    c["decisions"] = [{"id": d["id"], "text": f"{d['prompt']} → {d['state']}" + (f"：{d['answer']}" if d.get("answer") else ""),
                       "by": "user", "at": d.get("decidedAt")} for d in m["decisions"].values() if d["state"] != "pending"]
    c["plan"] = {"structure": {"digest": (m.get("kernelPlan") or {}).get("structureDigest"), "shape": m["shape"],
                               "waves": (m.get("kernelPlan") or {}).get("execution", {}).get("waves", []),
                               "units": [{"id": u["id"], "participant": u["participant"], "dependsOn": u["dependsOn"]}
                                         for u in m["proposal"]["units"]]},
                 "generated_by": m["planner"]}
    steps = []
    if m.get("executionMode") == "environment":
        for st_rec in m.get("envSteps", []):
            steps.append({"id": f"env-step-{st_rec['step']}", "title": "env-step-" + str(st_rec["step"]),
                          "state": "done", "depends_on": [], "evidence": [], "attempts": 1})
    for uid, s in status.items():
        st = STEP_MAP.get(s, "pending")
        d = m["decisions"].get("d-" + uid)
        if d and d["state"] == "pending":
            st = "blocked"  # 等待用户决定：接手方不得替用户决定
        steps.append({"id": uid, "title": wb.unit(m, uid)["purpose"][:200], "state": st,
                      "depends_on": [x for x in deps.get(uid, []) if x in status],
                      "evidence": [a["path"] for a in m["receipts"].get(uid, {}).get("artifacts", [])],
                      "attempts": m["attempts"].get(uid, 0)})
    c["steps"] = steps
    arts = {}
    for r in m["receipts"].values():
        for a in r.get("artifacts", []):
            arts[a["path"]] = {"path": a["path"], "sha256": a["sha256"], "bytes": a["bytes"], "role": "unit-output"}
    if m.get("executionMode") == "environment" and m["status"] == "completed":
        for d in m.get("deliverables") or []:
            rel = f"work/{gid}/{d}"
            f = g / "files" / rel
            if f.is_file():
                arts[rel] = {"path": rel, "sha256": sha256_file(f), "bytes": f.stat().st_size, "role": "env-deliverable"}
    for d in m["decisions"].values():
        if d.get("artifact"):
            f = g / "files" / d["artifact"]
            if f.is_file():
                arts[d["artifact"]] = {"path": d["artifact"], "sha256": sha256_file(f), "bytes": f.stat().st_size, "role": "user-decision"}
    c["artifacts"] = list(arts.values())
    c["calls"] = [{"call_id": r["invocationId"], "kind": r.get("capabilityId"),
                   "state": "completed" if r.get("status") == "succeeded" else ("unknown" if r.get("status") == "unknown" else "completed"),
                   "cost_micros": (0 if local_free(r) else None)} for r in execution.recorded(m)]
    snap = wb.org(gid).snapshot(gid)
    c["organization"] = {"seats": [{"id": s["id"], "key": s["key"], "state": s["state"], "authoritySeat": s["authoritySeat"],
                                    "owns": s["owns"]} for s in snap["stations"]],
                         "relations": snap["relations"]}
    decl = read_json(g / "presentation.json")
    c["presentation"] = {"spec": decl, "spec_digest": None}
    c["environment"]["capabilities"] = [{"id": x.get("id"), "tier": x.get("tier"), "available": x.get("available")}
                                        for x in execution.catalog()]
    c["authorization"] = {"boundaries": ["local-only", "zero-cost"], "allowed_write_roots": ["backend/data"],
                          "forbidden_branches": ["main", "task/d3-muse-validation"], "source_ref": "stage-e authority"}
    cost = cost_facts(m, host=getattr(wb,"project_host",None))
    c["budget"] = {"unit": "micros", "cap_micros": 0, "spent_micros": cost["spentMicros"], "held_micros": 0,
                   "extra_paid_api": False, "cost_known": cost["known"], "source_ref": cost["source"]}
    c["sources"] = []  # 现场文件会继续变化，来源指纹记录在 workbench 字段，避免把正常推进误判为漂移
    c["open_questions"] = [d["prompt"] for d in m["decisions"].values() if d["state"] == "pending"]
    c["next_actions"] = [uid for uid, s in status.items() if s == "pending"]
    c["workbench"] = {"status": m["status"], "paused": m["paused"], "reason": reason,
                      "executionMode": m.get("executionMode", "task_graph"),
                      "stateVersion": m.get("stateVersion", 0),
                      "kernelStateDigest": (m.get("kernelState") or {}).get("stateDigest"),
                      "sourceFingerprints": _sources(wb, gid),
                      "receipts": {k: {x: v.get(x) for x in ("invocationId", "status", "sandbox", "peakTreeRssKb", "durationMs")}
                                   for k, v in m["receipts"].items()}}
    trial = getattr(wb, "trial", None)
    if trial is not None:
        c["environment"]["trial"] = trial.identity()
    try:
        sealed = cap_mod.seal(root, c, repo=None if trial else REPO, artifacts_base=g / "files")
    except cap_mod.CapsuleError as e:
        m["log"].append({"sealError": str(e)[:300]})
        return None
    m["capsule"] = {"seq": sealed["seq"], "integrity": sealed["integrity"], "reason": reason}
    write_json(g / "meta.json", {**m, "updatedAt": int(time.time())})
    if hasattr(wb, "project_host"):
        wb.event(gid, "project_sealed")
    return sealed


def cold_handoff(wb: Workbench, gid: str) -> dict:
    """模拟新会话冷启动：丢弃内存实例，仅凭磁盘胶囊与现场文件接手并续跑。"""
    from .orchestrator import Workbench as WB
    fresh = WB(wb.root, adapter=wb.adapter)
    fresh.listeners = wb.listeners
    fresh.member_binding = getattr(wb, "member_binding", None)
    fresh.authority_config = getattr(wb, "authority_config", None)
    g = fresh.gdir(gid)
    m = fresh.meta(gid)
    if (m.get("delegation") or {}).get("coreScope"):
        fresh.delegation = wb.delegation
        if hasattr(wb, "project_host"):
            fresh.project_host = wb.project_host
    if not m.get("capsule"):
        raise ValueError("现场未封存或有未决动作，请先核对，禁止自动重放")
    report = resume_mod.resume(g / "continuity", artifacts_base=g / "files", repo=REPO)
    chain = cap_mod.verify_chain(g / "continuity")
    is_env = m.get("executionMode") == "environment"
    done_before = ([f"env-step-{s['step']}" for s in m.get("envSteps", [])] if is_env
                   else sorted(u for u, s in fresh.kstatus(m).items() if s == "done"))
    attempts_before = dict(m["attempts"])
    # 零漂移核对：内核现场摘要必须与封存时一致；胶囊所列产物由 resume 重新哈希
    sealed_digest = None
    latest = resume_mod.load_latest(g / "continuity")
    sealed_digest = (latest.get("workbench") or {}).get("kernelStateDigest")
    now_digest = (m.get("kernelState") or {}).get("stateDigest")
    drift = []
    if is_env:
        if (latest.get("workbench") or {}).get("stateVersion") != m.get("stateVersion", 0):
            drift.append("env_state_version_mismatch")
    elif sealed_digest != now_digest:
        drift.append("kernel_state_digest_mismatch")
    if any(report["artifacts"].get(k) for k in ("changed", "missing", "refused")):
        drift.append("artifact_drift")
    if not chain.get("ok"):
        drift.append("capsule_chain_broken")
    capsule_done = set(report["steps"]["done"])
    if not set(done_before) <= capsule_done | {d["unitId"] for d in m["decisions"].values()}:
        drift.append("done_steps_mismatch")
    entry = {"at": int(time.time()), "fromSession": m["sessions"][-1]["session"] if m["sessions"] else None,
             "toSession": fresh.session, "capsuleSeq": report["capsule_seq"], "capsuleIntegrity": report["capsule_integrity"],
             "resumeStatus": report["status"], "chainOk": chain.get("ok"), "drift": drift,
             "doNotRedo": report["do_not_redo"], "doNotReplay": report["do_not_replay"],
             "userExplanationRequired": report["user_explanation_required"], "doneBefore": done_before}
    if drift:
        raise ValueError("现场与封存版本不一致，禁止接手")
    (g / "handoff-brief.md").write_text(report["brief"], encoding="utf-8")
    m["sessions"].append({"session": fresh.session, "event": "cold-handoff", "at": int(time.time())})
    m["handoffs"].append(entry)
    fresh.save(m)
    fresh.event(gid, "cold_handoff", **{k: entry[k] for k in ("toSession", "resumeStatus", "drift")})
    if m["status"] != "needs_reconcile" and (m["status"] in ("running", "paused", "paused_by_authority") if is_env else report["status"] in ("continue", "waiting")):
        fresh.advance(gid)
    m = fresh.meta(gid)
    done_after = ([f"env-step-{s['step']}" for s in m.get("envSteps", [])] if is_env
                  else sorted(u for u, s in fresh.kstatus(m).items() if s == "done"))
    rerun = ([] if is_env else [u for u in done_before if m["attempts"].get(u, 0) != attempts_before.get(u, 0)])
    entry.update({"doneAfter": done_after, "continuedUnits": sorted(set(done_after) - set(done_before)),
                  "rerunCompletedUnits": rerun, "statusAfter": m["status"]})
    m["handoffs"][-1] = entry
    fresh.save(m)
    seal(fresh, m, "after-handoff")
    if m["status"] == "completed":
        independent_verify(fresh, gid)
    view = fresh.view(gid)
    view["handoff"] = entry
    view["brief"] = report["brief"]
    return view


def independent_verify(wb: Workbench, gid: str, *, automatic=False) -> dict:
    g = wb.gdir(gid)
    m = wb.meta(gid)
    trial = getattr(wb, "trial", None)
    head = trial.revision if trial else subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    spec = {"repo": str(REPO), "continuity_root": str(g / "continuity"), "artifacts_base": str(g / "files"),
            "allowed_write_roots": [],
            "commands": [{"name": "state-readable", "argv": [sys.executable, "-I", "-B", "-c",
                          "import json,sys;json.load(open(sys.argv[1]))",
                          str(g / ("env-state.json" if (m.get("executionMode") == "environment" and (g / "env-state.json").is_file()) else ("meta.json" if m.get("executionMode") == "environment" else "kernel-plan.json")))]}],
            "limits": {"memory_target_bytes": 8 * 1024 ** 3}}
    if hasattr(wb, "project_host"):
        # Invalidate a prior pass before rechecking. A lost verifier cannot leave
        # either its old pass or an intermediate machine-only pass visible.
        write_json(g / "verification-report.json", {
            "verifiedCapsule": (m.get("capsule") or {}).get("integrity"),
            "verdict": "PENDING", "task_passed": False, "integrity_passed": False})
    report = verify_mod.verify(spec, trial=trial,
                               report_path=None if hasattr(wb, "project_host") else g / "verification-report.json")
    receipts = execution.recorded(m)
    peaks = [r.get("peakTreeRssKb") or 0 for r in receipts]
    remote = {}
    for ref in (() if trial else ("origin/main", "origin/task/d3-muse-validation", "origin/HEAD")):
        result = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"refs/remotes/{ref}^{{commit}}"],
                                cwd=REPO, capture_output=True, text=True)
        remote[ref] = result.stdout.strip() if result.returncode == 0 else ""
    report["workbench"] = {
        "head": head, "remoteRefs": remote, "missingRemoteRefs": [r for r, sha in remote.items() if not sha],
        "runtimeReceipts": len(receipts),
        "sandboxedReceipts": sum(1 for r in receipts if str(r.get("sandbox", "")).startswith("bwrap")),
        "maxUnitPeakTreeRssKb": max(peaks) if peaks else 0,
        "totalUnitDurationMs": sum(r.get("durationMs") or 0 for r in receipts),
        "sandboxes": sorted({str(r.get("sandbox")) for r in receipts}),
        # 额外付费接口调用被 $0 规则拦截，确定为 0；但总费用在存在未知费用调用时必须为 null
        "extraPaidSpendUsd": 0,
        "cost": cost_facts(m, host=getattr(wb,"project_host",None)),
    }
    report.update(split_verdicts(wb, m, report, recheck=True))
    report["verifiedCapsule"] = (m.get("capsule") or {}).get("integrity")
    if automatic:
        report["automaticDeliveryCheck"] = True
    write_json(g / "verification-report.json", report)
    if not hasattr(wb, "project_host"):
        write_json(g / "integrity-view-cache.json", {"seq": (m.get("capsule") or {}).get("seq"), "verdict": report.get("verdict")})
    return report


def split_verdicts(wb: Workbench, m: dict, report: dict, *, recheck=False) -> dict:
    """把「现场完整性通过」与「真实任务通过」拆成两个独立的一等结论。

    integrity_passed：胶囊哈希链、回执与内核现场可读、git 边界、资源与费用口径等现场完整性检查全部通过。
    task_passed：目标真实 completed、所有单元 done、执行单元回执 succeeded 且 exitCode 为 0/缺省、
    声明的交付物真实落盘且非空、没有未决审批/阻断/结果不明。任务 blocked 时 task_passed 必为 False。
    """
    integrity = report.get("verdict") == "PASS"
    trial = getattr(wb, "trial", None)
    if trial is not None and integrity and not (trial.matches(report) and trial.intact()):
        integrity = False
        report = dict(report, verdict="FAIL", failing=["authorization_boundary"])
    if m.get("capsule"):
        try:
            latest = resume_mod.load_latest(wb.gdir(m["goalId"]) / "continuity")
            drift = resume_mod.reconcile_artifacts(latest, wb.gdir(m["goalId"]) / "files")
            stale = (latest["integrity"] != m["capsule"]["integrity"]
                     or any(drift[k] for k in ("changed", "missing", "refused")))
        except (OSError, ValueError, KeyError, cap_mod.CapsuleError, resume_mod.ResumeError):
            stale = True
        if stale:
            return {"integrity_passed": False, "task_passed": False, "overall": "neither_passed",
                    "taskVerdict": {"passed": False, "status": m["status"], "reasons": ["sealed_evidence_changed"]},
                    "integrityVerdict": {"passed": False, "sourceVerdict": "FAIL", "failing": ["sealed_evidence_changed"]}}
    if m.get("executionMode") == "environment":
        return _split_env_verdicts(wb, m, report, integrity)
    status = wb.kstatus(m) if m.get("kernelPlan", {}) and m["kernelPlan"].get("execution") else {}
    reasons = []
    if m["status"] != "completed":
        reasons.append("goal_status=" + str(m["status"]))
    not_done = sorted(u for u, s in status.items() if s != "done")
    if not_done:
        reasons.append("units_not_done=" + ",".join(not_done))
    bad = []
    for uid, r in m.get("receipts", {}).items():
        if r.get("status") != "succeeded" or (r.get("exitCode") not in (0, None)):
            bad.append(uid)
    if bad:
        reasons.append("failed_receipts=" + ",".join(sorted(bad)))
    deliverables = []
    for u in m["proposal"]["units"]:
        for d in u.get("produces") or []:
            deliverables.append(d)
    missing = []
    for d in deliverables:
        f = wb.gdir(m["goalId"]) / "files" / "work" / m["goalId"] / d
        if not f.is_file() or f.stat().st_size == 0:
            missing.append(d)
    if m.get("deliverable"):
        f = wb.gdir(m["goalId"]) / "files" / m["deliverable"]
        if not f.is_file() or not f.read_text("utf-8", errors="replace").strip():
            missing.append(m["deliverable"])
    elif not deliverables:
        # 模型未声明 produces 时，以真实落盘且非空的执行产物作为交付证据（仍要求 completed 与回执成功）
        arts = [a for r in m.get("receipts", {}).values() for a in r.get("artifacts", []) or []]
        real = [a for a in arts if (wb.gdir(m["goalId"]) / "files" / a["path"]).is_file()
                and (wb.gdir(m["goalId"]) / "files" / a["path"]).stat().st_size > 0]
        if not real:
            missing.append("(no deliverable declared and no non-empty artifact)")
    if missing:
        reasons.append("deliverable_missing_or_empty=" + ",".join(sorted(set(missing))))
    if any(d["state"] == "pending" for d in m.get("decisions", {}).values()):
        reasons.append("pending_decision")
    if hasattr(wb, "project_host"):
        from .project_verification import check_receipts, evidence_current
        from batch2_protocol import Refusal
        try:
            if not m.get("capsule") or not check_receipts(wb.project_host, m):
                integrity = False
                reasons.append("project_receipts_incomplete")
            elif not reasons and not evidence_current(wb.project_host, m, recheck=recheck):
                reasons.append("project_evidence_incomplete")
            elif not recheck and not reasons and report.get("verifiedCapsule") == m["capsule"]["integrity"]:
                if report.get("task_passed") is not True or report.get("integrity_passed") is not True:
                    reasons.append("project_reverification_required")
        except (Refusal, KeyError, TypeError, ValueError, OSError) as exc:
            # Keep private evidence and keys out of logs. A local diagnosis can
            # distinguish unavailable storage from an explicit refusal.
            logging.warning("Project evidence unavailable during verification (%s)",type(exc).__name__)
            integrity = False
            reasons.append("project_evidence_unavailable")
    task = not reasons
    return {"integrity_passed": integrity,
            "integrityVerdict": {"passed": integrity, "sourceVerdict": report.get("verdict"),
                                  "failing": report.get("failing", [])},
            "task_passed": task,
            "taskVerdict": {"passed": task, "status": m["status"], "reasons": reasons},
            "overall": ("task_and_integrity_passed" if task and integrity else
                         "integrity_passed_task_not_passed" if integrity else
                         "task_passed_integrity_failed" if task else "neither_passed")}


def local_free(receipt: dict) -> bool:
    """本机零费用能力（fn.*/cmd.*/svc.* 本地执行）费用确定为 0；其余能力费用未知，不得记 0。"""
    return str(receipt.get("capabilityId") or "").split(".")[0] in ("fn", "cmd", "svc")


def cost_facts(m: dict, *, host=None) -> dict:
    if any("refusalReceipt" in r for r in m.get("receipts",{}).values()):
        from . import admission_refusal
        if host is None or not admission_refusal.blocked(host,m):
            return {"spentMicros":None,"known":False,"source":"本机接纳和结算依据需核对"}
    planning = (m.get("provenance") or {})
    # 只要发生过非 free 线路的真实模型调用（即使最终回退到本地规划器），费用就是未知
    model_used = planning.get("origin") in ("model", "protocol_test_harness") or bool(m.get("modelCalls"))
    unknown_units = [k for k, r in m.get("receipts", {}).items() if not local_free(r)]
    if model_used and planning.get("funding") != "free":
        return {"spentMicros": None, "known": False, "source": "模型线路费用未知，不按 0 计"}
    if unknown_units:
        return {"spentMicros": None, "known": False, "source": "存在费用未知的能力调用，不按 0 计: " + ", ".join(unknown_units)}
    return {"spentMicros": 0, "known": True, "source": "仅本机零费用能力" + ("；模型线路声明为 free" if model_used else "")}


def integrity_report(wb: Workbench, m: dict, *, persist=True) -> dict:
    """视图用的现场完整性结论：与独立核验同一套 verify，按最新胶囊序号缓存，避免每次刷新重复全量校验。"""
    g = wb.gdir(m["goalId"])
    seq = (m.get("capsule") or {}).get("seq")
    if hasattr(wb, "project_host"):
        # One atomic record for project task and integrity. A stale seq cache
        # must not resurrect a pass while an explicit recheck is interrupted.
        saved = read_json(g / "verification-report.json", {}) or {}
        if seq is not None and saved.get("verifiedCapsule") == m["capsule"]["integrity"]:
            return {**saved, "verdict": "PASS" if saved.get("integrity_passed") is True else "FAIL"}
        return {"verdict": None}
    cache = g / "integrity-view-cache.json"
    try:
        c = json.loads(cache.read_text("utf-8"))
    except FileNotFoundError:
        c = None
    except (OSError, ValueError) as error:
        logging.getLogger(__name__).warning("Integrity cache read failed (%s)", type(error).__name__)
        c = None
    if (isinstance(c, dict) and type(c.get("seq")) is int and c["seq"] == seq
            and c.get("verdict") in ("PASS", "FAIL")):
        return {"verdict": c["verdict"]}
    if seq is None or not persist:
        return {"verdict": None}
    state_file = g / ("env-state.json" if (m.get("executionMode") == "environment" and (g / "env-state.json").is_file()) else ("meta.json" if m.get("executionMode") == "environment" else "kernel-plan.json"))
    spec = {"repo": str(REPO), "continuity_root": str(g / "continuity"), "artifacts_base": str(g / "files"),
            "allowed_write_roots": [],
            "commands": [{"name": "state-readable", "argv": [sys.executable, "-c",
                          "import json,sys;json.load(open(sys.argv[1]))", str(state_file)]}],
            "limits": {"memory_target_bytes": 8 * 1024 ** 3}}
    try:
        verdict = verify_mod.verify(spec).get("verdict")
    except Exception:  # noqa: BLE001
        verdict = None
    try:
        cache.write_text(json.dumps({"seq": seq, "verdict": verdict}), "utf-8")
    except OSError as error:
        logging.getLogger(__name__).warning(
            "Integrity cache write failed (%s)", type(error).__name__)
    return {"verdict": verdict}


def _split_env_verdicts(wb: Workbench, m: dict, report: dict, integrity: bool) -> dict:
    reasons = []
    if m["status"] != "completed":
        reasons.append("goal_status=" + str(m["status"]))
    gate = m.get("commitGate") or {}
    if not gate.get("passed"):
        reasons.append("commit_gate_failed:" + ",".join(gate.get("reasons") or ["not_passed"]))
    for d in m.get("deliverables") or []:
        f = wb.gdir(m["goalId"]) / "files" / "work" / m["goalId"] / d
        if not f.is_file() or f.stat().st_size == 0:
            reasons.append("deliverable_missing_or_empty=" + d)
    sb = [(rid, r) for rid, r in m.get("receipts", {}).items() if str(rid).startswith("env-")]
    if sb:
        if any(r.get("status") == "unknown" for _, r in sb):
            reasons.append("unknown_sandbox_receipt")
        if sb[-1][1].get("status") != "succeeded" or sb[-1][1].get("exitCode") not in (0, None):
            reasons.append("last_sandbox_failed=" + sb[-1][0])
    task = not reasons
    return {"integrity_passed": integrity,
            "integrityVerdict": {"passed": integrity, "sourceVerdict": report.get("verdict"), "failing": report.get("failing", [])},
            "task_passed": task, "taskVerdict": {"passed": task, "status": m["status"], "reasons": reasons},
            "overall": ("task_and_integrity_passed" if task and integrity else
                        "integrity_passed_task_not_passed" if integrity else
                        "task_passed_integrity_failed" if task else "neither_passed")}


# ---- Optional stable-member bridge; Stage E remains the task/receipt authority ----
def record_stage_e_member_facts(wb: Workbench, m: dict, store_path: str | Path,
                                project_id: str, assignments_by_unit: dict,
                                *, leases_by_assignment: dict | None = None,
                                fences_by_invocation: dict | None = None) -> dict:
    """Link existing Stage E receipt files to explicit member assignments.

    `assignments_by_unit` is supplied by the caller after authorization; this
    function never treats proposal participants, station keys or sessions as a
    member identity. Only receipt URIs and digests are added to the member index.
    """
    import re
    from members import LeaseConflict, MemberStore

    if not isinstance(assignments_by_unit, dict):
        raise ValueError("explicit unit-to-assignment mapping is required")
    leases_by_assignment = leases_by_assignment or {}
    fences_by_invocation = fences_by_invocation or {}
    if not isinstance(leases_by_assignment, dict) or not isinstance(fences_by_invocation, dict):
        raise ValueError("lease and late-fence mappings must be explicit dictionaries")
    store = MemberStore(store_path)
    gid = m["goalId"]
    goal_dir = Path(wb.gdir(gid)).resolve(strict=True)
    runtime_dir = goal_dir / "runtime"
    receipt_dir = runtime_dir / "receipts"
    if (runtime_dir.is_symlink() or receipt_dir.is_symlink()
            or not runtime_dir.is_dir() or not receipt_dir.is_dir()):
        raise ValueError("authoritative Stage E receipt directory is unavailable")
    trusted_receipt_dir = receipt_dir.resolve(strict=True)
    linked, skipped = [], []
    for unit_key, summary in (m.get("receipts") or {}).items():
        if not isinstance(summary, dict):
            skipped.append({"unit": unit_key, "reason": "invalid_summary"})
            continue
        invocation = summary.get("invocationId")
        assignment_id = assignments_by_unit.get(summary.get("unitId") or unit_key)
        if not assignment_id:
            skipped.append({"unit": unit_key, "reason": "no_explicit_member_assignment"})
            continue
        if not isinstance(invocation, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}", invocation):
            skipped.append({"unit": unit_key, "reason": "no_valid_invocation"})
            continue
        receipt_path = receipt_dir / (invocation + ".json")
        if receipt_path.is_symlink() or not receipt_path.is_file():
            skipped.append({"unit": unit_key, "reason": "authoritative_receipt_missing"})
            continue
        if receipt_path.resolve(strict=True).parent != trusted_receipt_dir:
            skipped.append({"unit": unit_key, "reason": "receipt_outside_trusted_directory"})
            continue
        raw = receipt_path.read_bytes()
        try:
            receipt = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            skipped.append({"unit": unit_key, "reason": "authoritative_receipt_invalid"})
            continue
        if not isinstance(receipt, dict) or receipt.get("invocationId") != invocation:
            skipped.append({"unit": unit_key, "reason": "receipt_identity_mismatch"})
            continue
        outcome = receipt.get("status")
        if outcome not in ("succeeded", "failed", "unknown", "cancelled"):
            skipped.append({"unit": unit_key, "reason": "receipt_outcome_unrecognized"})
            continue
        if summary.get("status") is not None and summary["status"] != outcome:
            skipped.append({"unit": unit_key, "reason": "receipt_outcome_mismatch"})
            continue
        assignment = store.get_assignment(assignment_id)
        unit_id = summary.get("unitId") or unit_key
        if (assignment["project_id"] != project_id or assignment["goal_ref"] not in (None, gid)
                or assignment["unit_ref"] not in (None, unit_id)):
            raise ValueError("member assignment does not cover this project and goal")
        evidence = [{"kind": "task_receipt", "ref": f"stage-e://{gid}/runtime/receipts/{invocation}",
                     "sha256": __import__("hashlib").sha256(raw).hexdigest()}]
        source_ref = f"stage-e://{gid}/runtime/receipts/{invocation}"
        lease = leases_by_assignment.get(assignment_id)
        fact = None
        if lease is not None:
            if (lease.get("assignment_id") != assignment_id or lease.get("member_id") != assignment["member_id"]
                    or lease.get("project_id") != project_id or lease.get("goal_ref") != gid
                    or lease.get("unit_ref") != unit_id):
                raise ValueError("lease proof does not match the explicit member assignment")
            if (receipt.get("runtimeId") is not None and receipt["runtimeId"] != lease.get("runtime_id")
                    or receipt.get("modelId") is not None and receipt["modelId"] != lease.get("model_id")):
                raise ValueError("receipt runtime or model does not match the lease proof")
            try:
                fact = store.record_execution_receipt(
                    assignment_id, lease, source_system="stage-e", source_ref=source_ref,
                    receipt_bytes=raw, evidence=evidence, outcome=outcome,
                    action_label="stage-e-invocation")
            except LeaseConflict:
                # A persisted original fence permits attribution only; it cannot restore control.
                late_fence = lease.get("fence")
        else:
            late_fence = fences_by_invocation.get(invocation)
        if fact is None:
            if type(late_fence) is not int or late_fence < 1:
                skipped.append({"unit": unit_key, "reason": "no_member_lease_proof"})
                continue
            fact = store.record_execution_result(
                assignment_id, project_id=project_id, goal_ref=gid, unit_ref=unit_id,
                fence=late_fence, source_ref=source_ref, receipt_bytes=raw,
                evidence=evidence, outcome=outcome)
        linked.append({"unit": unit_key, "invocation": invocation, "fact_id": fact["fact_id"]})
    return {"linked": linked, "skipped": skipped}


def handoff_member_control(store_path: str | Path, old_lease: dict, new_assignment_id: str,
                           *, runtime_id: str, model_id: str, evidence: list[dict],
                           ttl_seconds: int = 60, now: float | None = None) -> dict:
    """Atomically transfer one member's task control to an eligible successor."""
    from members import MemberStore
    return MemberStore(store_path).handoff_control(
        old_lease, new_assignment_id, runtime_id=runtime_id, model_id=model_id,
        evidence=evidence, ttl_seconds=ttl_seconds, now=now)

"""Stage E · 结果不明（unknown）人工核对与服务进程重启后的现场恢复。

- reconcile_unit：人工确认 unknown 单元的实际结果（done / failed），必须附核对依据；
  经真实 genkernel apply 落定（unknown 只允许对账为 done/failed，不允许重放），写审计日志，
  解除 needs_reconcile 阻断后安全继续。done 的单元不会被重新执行。
- recover_after_restart：新服务进程启动时扫描磁盘现场；上个进程在执行中被杀而停在 running 的单元，
  按“结果不明”处理为 unknown（绝不自动重放），等待人工核对。
"""
from __future__ import annotations

import fcntl
import json
import time

from .orchestrator import Workbench


def _audit(wb: Workbench, gid: str, rec: dict) -> None:
    with open(wb.gdir(gid) / "reconcile-audit.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def unknown_units(wb: Workbench, m: dict) -> list[str]:
    return sorted(u for u, s in wb.kstatus(m).items() if s == "unknown")


def reconcile_unit(wb: Workbench, gid: str, unit_id: str, outcome: str, evidence: str, actor: str = "owner") -> dict:
    from .handoff import seal
    if outcome not in ("done", "failed"):
        raise ValueError("outcome 必须是 done 或 failed（unknown 不重放，不支持 retry）")
    evidence = (evidence or "").strip()
    if not evidence:
        raise ValueError("人工核对必须写明核对依据")
    with wb.lock:
        m = wb.meta(gid)
        status = wb.kstatus(m)
        if status.get(unit_id) != "unknown":
            raise ValueError("单元 %s 当前状态为 %s，不是结果不明，无需核对" % (unit_id, status.get(unit_id)))
        attempts_before = dict(m["attempts"])
        cost = m["receipts"].get(unit_id, {}).get("costMicros", None)
        receipt = {"unitId": unit_id, "outcome": outcome, "note": "manual reconcile: " + evidence[:300]}
        if isinstance(cost, int):
            receipt["actualCostMicros"] = cost
        wb.apply_receipts(m, [receipt])
        org = wb.org(gid)
        unit = wb.unit(m, unit_id)
        snap = org.snapshot(gid)["stations"]
        for s in snap:
            if s["key"] == unit.get("participant") and s["state"] == "needs_reconcile":
                try:
                    org.reconcile(s["id"], outcome, evidence)
                except Exception as e:  # noqa: BLE001
                    m["log"].append({"reconcileStationError": str(e)[:200]})
        rec = {"at": int(time.time()), "goalId": gid, "unitId": unit_id, "from": "unknown", "to": outcome,
               "evidence": evidence[:500], "actor": actor, "session": wb.session,
               "attemptsBefore": attempts_before.get(unit_id, 0)}
        m.setdefault("reconciliations", []).append(rec)
        _audit(wb, gid, rec)
        remaining = unknown_units(wb, m)
        if not remaining:
            m["status"] = "running" if outcome == "done" else "blocked"
        wb.save(m)
        wb.event(gid, "unit_reconciled", unitId=unit_id, outcome=outcome, remaining=remaining)
        if not remaining and outcome == "done" and not m["paused"]:
            wb.advance(gid)
        m = wb.meta(gid)
        seal(wb, m, "reconcile:" + unit_id)
        rerun = [u for u, n in attempts_before.items() if u == unit_id and m["attempts"].get(u, 0) != n]
        view = wb.view(gid)
        view["reconciliation"] = dict(rec, remainingUnknown=unknown_units(wb, m), reconciledUnitRerun=bool(rerun),
                                      statusAfter=m["status"])
        return view


def recover_after_restart(wb: Workbench) -> list[dict]:
    out = []
    for row in wb.list_goals():
        gid = row["id"]
        from .request_identity import command, Busy
        try:
            with command(wb, gid):
                host = getattr(wb, "project_host", None)
                if host is None:
                    _recover_one(wb, gid, out)
                    continue
                # Direct Workbench.advance callers hold only the delegation lock.
                # Never mark a live worker unknown, even across server processes.
                with (wb.gdir(gid) / ".delegation.lock").open("a") as lock:
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue
                    _recover_one(wb, gid, out, host)
        except (KeyError, Busy):
            continue
    return out


def _hold_interrupted(host, gid, uid, rec):
    """Only B may classify or hold the original reservation. Never release or settle."""
    from batch2_protocol import Refusal
    from .batch2_dispatch import call
    from .org_bridge import restore_lease

    try:
        ticket = restore_lease(rec).appointment.ticket
        if (ticket.goal_id, ticket.unit_id, ticket.invocation_id) != (gid, uid, rec["invocation_id"]):
            raise ValueError("interrupted ticket mismatch")
        key = host.key(ticket)
        row = call(host.ports, key, "B", "lookup")
        if row["state"] == "sending":
            call(host.ports, key, "B", "hold", reservation_id=row["reservation_id"], reason="OUTCOME_UNKNOWN")
    except (Refusal, ValueError, KeyError, TypeError):
        # No authority to infer the charge. The goal must still stop.
        rec["restartHoldUnconfirmed"] = True


def _recover_one(wb, gid, out, host=None):
    m = wb.meta(gid)
    if not m.get("kernelPlan") or not m["kernelPlan"].get("execution"):
        return
    running = sorted(u for u, s in wb.kstatus(m).items() if s == "running")
    if host is not None:
        from batch2_protocol import Refusal
        from .org_bridge import unresolved

        data = m.get("delegation") or {}
        if data.get("coreScope") != host.scope:
            return
        # A completed kernel operation may still lack settlement confirmation.
        # Leave settled review requests intact. Recovery never supplies a verdict.
        if not running and (m["status"] == "needs_reconcile" or not unresolved(data)):
            return
        try:
            host._check_goal(gid)
        except Refusal:
            return
        latest = {r["unit_id"]: r for r in data["history"]}
        for uid in running:
            rec = latest.get(uid)
            if rec and rec["phase"] in ("dispatching", "started"):
                _hold_interrupted(host, gid, uid, rec)
                rec["interruptedPhase"] = rec["phase"]
                rec["phase"] = "unknown"
    elif not running:
        return
    if running:
        wb.apply_receipts(m, [{"unitId": u, "outcome": "unknown"} for u in running])
    m["status"] = "needs_reconcile"
    m["sessions"].append({"session": wb.session, "event": "restart-recovery", "at": int(time.time())})
    m["log"].append({"restartRecovery": {"runningToUnknown": running}})
    wb.save(m)
    wb.event(gid, "restart_recovery", units=running)
    out.append({"goalId": gid, "runningToUnknown": running})

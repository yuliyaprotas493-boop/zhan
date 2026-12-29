"""生成式组织 · 任务接力与回收：交接包发出/接受、失联/过期回收、现场快照。"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path
import os
import time

try:
    from .org_base import (  # noqa: F401
        CONTRACT,
        LIVE_STATES,
        OrgError,
        TERMINAL_STATES,
        _contains_secret,
        _emit,
        _norm_path,
        _overlap,
        host_memory,
        pid_alive,
    )
except ImportError:  # 以顶层模块方式加载（runner / 测试把 genorg 目录加入 sys.path）
    from org_base import (  # noqa: F401
        CONTRACT,
        LIVE_STATES,
        OrgError,
        TERMINAL_STATES,
        _contains_secret,
        _emit,
        _norm_path,
        _overlap,
        host_memory,
        pid_alive,
    )


class HandoffMixin:
    def offer_handoff(self, from_sid, to_sid, packet):
        def op(doc, events, now):
            a, b = self._station(doc, from_sid), self._station(doc, to_sid)
            if a["goalId"] != b["goalId"]:
                raise OrgError("handoff-across-goals")
            if a["state"] not in LIVE_STATES:
                raise OrgError("handoff-source-not-live", state=a["state"])
            if b["state"] in TERMINAL_STATES:
                raise OrgError("handoff-target-terminal", state=b["state"])
            if not isinstance(packet, dict):
                raise OrgError("invalid-handoff-packet")
            if _contains_secret(packet):
                raise OrgError("handoff-contains-secret-shape")
            g = doc["goals"][a["goalId"]]
            if packet.get("intentGeneration", g["intentGeneration"]) != g["intentGeneration"]:
                raise OrgError("stale-intent-generation", current=g["intentGeneration"])
            completed = []
            for c in packet.get("completed", []):
                p = _norm_path(c["path"] if isinstance(c, dict) else c)
                rec = {"path": p}
                fp = Path(doc.get("workspaceRoot", ".")) / p
                if fp.is_file():
                    rec["sha256"] = hashlib.sha256(fp.read_bytes()).hexdigest()
                    if isinstance(c, dict) and c.get("sha256") and c["sha256"] != rec["sha256"]:
                        raise OrgError("handoff-artifact-digest-mismatch", path=p)
                elif isinstance(c, dict) and c.get("required", True):
                    raise OrgError("handoff-artifact-missing", path=p)
                completed.append(rec)
            # 接替者必须有权承担来源工位的动作（在同一信封内）
            for act in a["actions"]:
                if act not in b["actions"] and act not in g["envelope"]["allowedActions"]:
                    raise OrgError("successor-lacks-action", action=act)
            hid = f"h-{from_sid}-{to_sid}-{len(doc['handoffs']) + 1}"
            doc["handoffs"][hid] = {
                "id": hid, "goalId": a["goalId"], "from": from_sid, "to": to_sid, "state": "offered",
                "offeredAt": now,
                "packet": {"contract": "genorg.handoff.v1", "intentGeneration": g["intentGeneration"],
                           "completed": completed, "remaining": list(packet.get("remaining", [])),
                           "unknownCalls": list(packet.get("unknownCalls", [])),
                           "notes": str(packet.get("notes", ""))[:1000],
                           "transferOwns": bool(packet.get("transferOwns", True))},
            }
            a["pendingHandoff"] = hid
            _emit(doc, events, "handoff_offered", now, handoffId=hid, **{"from": from_sid, "to": to_sid})
            return {"ok": True, "handoffId": hid}
        return self._tx(op)

    def accept_handoff(self, hid, by_sid):
        """接替者确认接手：属主锁原子转移，来源工位终结为 handed_off。
        未知调用随包传递，接替者不得重放。"""
        def op(doc, events, now):
            h = doc["handoffs"].get(hid)
            if not h:
                raise OrgError("unknown-handoff")
            if h["state"] != "offered":
                raise OrgError("handoff-not-open", state=h["state"])
            if by_sid != h["to"]:
                raise OrgError("handoff-acceptor-mismatch")
            a, b = self._station(doc, h["from"]), self._station(doc, h["to"])
            if h["packet"]["transferOwns"]:
                for p in a["owns"]:
                    for o in doc["stations"].values():
                        if o["id"] in (a["id"], b["id"]) or o["state"] in TERMINAL_STATES \
:
                            continue
                        if any(_overlap(p, y) for y in o["owns"]):
                            raise OrgError("file-owner-clash", withStation=o["id"], path=p)
                b["owns"] = sorted(set(b["owns"]) | set(a["owns"]))
            # 依赖改接到接替者
            for r in doc["relations"]:
                if r["to"] == a["id"] and r["kind"] == "depends_on":
                    r["to"] = b["id"]
            killed = self._stop_process(a)
            self._terminate(doc, events, a, "handed_off", now, "handoff:" + hid, killed=killed)
            a["successor"] = b["id"]
            h["state"], h["acceptedAt"] = "accepted", now
            b["inheritedFrom"] = a["id"]
            _emit(doc, events, "handoff_accepted", now, handoffId=hid, **{"from": a["id"], "to": b["id"]},
                  transferredOwns=b["owns"])
            return {"ok": True, "handoffId": hid, "successor": b["id"], "owns": b["owns"],
                    "unknownCalls": h["packet"]["unknownCalls"], "state": b["state"]}
        return self._tx(op)

    # ---- reaping: 过期租约、进程死亡、空闲
    def reap(self, force_dead=False):
        """显式回收。force_dead=True 时，已退出且未报告的进程立即判为结果不明
        （宿主已确认不会再补交结果，例如驱动收取结果之后）。"""
        def op(doc, events, now):
            return {"ok": True, "reaped": [e for e in events if e["kind"].startswith("station_")]}
        return self._tx(op, force_dead=force_dead)

    def _reap(self, doc, events, now, *, force_dead=False):
        changed = False
        ttl = doc["limits"]["leaseTtlSec"]
        grace = 0 if force_dead else doc["limits"].get("reportGraceSec", 30)
        for s in doc["stations"].values():
            if s["state"] not in ("active",):
                continue
            if s.get("pid") and not pid_alive(s["pid"], s.get("pidStart")):
                # 进程已退出但没有 complete/fail。宿主可能正在收取结果，先记
                # 退出时刻；超过宽限仍无报告才判结果不明，不重放、锁保留待核对。
                if s.get("exitedSeenAt") is None:
                    changed = True
                    s["exitedSeenAt"] = now
                    if grace > 0:
                        continue
                if now - float(s["exitedSeenAt"]) < grace:
                    continue
                s["state"] = "needs_reconcile"
                s["pid"] = None
                _emit(doc, events, "station_needs_reconcile", now, station=s["id"], reason="process-exited-without-report")
                continue
            if now - float(s.get("heartbeatAt") or 0) > ttl:
                killed = self._stop_process(s)
                self._terminate(doc, events, s, "expired", now, "lease-expired", killed=killed)
        # 共享板防膨胀
        win = doc["limits"]["boardWindow"]
        if len(doc["board"]) > win:
            doc["board"] = doc["board"][-win:]
            changed = True
        return changed or bool(events)

    # ---- projection for frontend / continuity (只读)
    def snapshot(self, goal_id=None):
        with self.store.locked():
            doc = self.store.load()
            stations = [s for s in doc["stations"].values() if goal_id is None or s["goalId"] == goal_id]
            live = [s for s in stations if s["state"] in LIVE_STATES]
            return {
                "contract": CONTRACT, "revision": doc["revision"],
                "goals": {k: {"intentGeneration": v["intentGeneration"], "envelope": v["envelope"]}
                          for k, v in doc["goals"].items() if goal_id is None or k == goal_id},
                "stations": [{k: s.get(k) for k in (
                    "id", "goalId", "key", "responsibility", "authoritySeat", "actions", "owns",
                    "state", "resource", "pid", "generation", "waitingFor", "successor",
                    "inheritedFrom", "staleIntent", "artifacts", "deliverable")} for s in stations],
                "relations": [r for r in doc["relations"] if goal_id is None or r["goalId"] == goal_id],
                "handoffs": list(doc["handoffs"].values()),
                "board": [p for p in doc["board"] if goal_id is None or p["goalId"] == goal_id][-200:],
                "resources": {"liveStations": len(live),
                              "liveProcesses": sum(1 for s in live if s.get("pid")),
                              "memoryReservedMb": sum(s.get("memoryMb", 0) for s in live
                                                      if s["state"] != "waiting"),
                              "limits": doc["limits"], "hostMemoryMb": dict(zip(("total", "available"), host_memory()))},
            }

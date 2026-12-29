"""生成式组织 · 调度与资源：激活工位、选择执行资源（付费/配额/内存）、绑定进程、心跳、写入属主核验、职责调整与扩缩。"""
from __future__ import annotations

import sys
import time
import os
import time

try:
    from .org_base import (  # noqa: F401
        LIVE_STATES,
        OrgError,
        RELATIONS,
        REVIEW_ACTIONS,
        TERMINAL_STATES,
        _digest,
        _emit,
        _norm_path,
        _overlap,
        formal_permits,
        host_memory,
        pid_alive,
        proc_start_token,
    )
except ImportError:  # 以顶层模块方式加载（runner / 测试把 genorg 目录加入 sys.path）
    from org_base import (  # noqa: F401
        LIVE_STATES,
        OrgError,
        RELATIONS,
        REVIEW_ACTIONS,
        TERMINAL_STATES,
        _digest,
        _emit,
        _norm_path,
        _overlap,
        formal_permits,
        host_memory,
        pid_alive,
        proc_start_token,
    )


class SchedulingMixin:
    def activate(self, sid, prefer=None):
        def op(doc, events, now):
            s = self._station(doc, sid)
            if s["state"] not in ("proposed", "waiting"):
                raise OrgError("station-not-activatable", state=s["state"])
            if s.get("staleIntent"):
                raise OrgError("station-from-stale-intent", station=sid)
            unmet = self._unmet(doc, sid)
            if unmet:
                s["state"] = "waiting"
                s["waitingFor"] = unmet
                _emit(doc, events, "station_waiting", now, station=sid, waitingFor=unmet)
                return {"ok": True, "station": sid, "state": "waiting", "waitingFor": unmet}
            choice = self._select_resource(doc, s, prefer)
            if not choice["ok"]:
                s["state"] = "waiting"
                s["waitingFor"] = [choice["reason"]]
                _emit(doc, events, "station_waiting", now, station=sid, waitingFor=s["waitingFor"])
                return {"ok": True, "station": sid, "state": "waiting", **choice}
            s["state"] = "active"
            s["resource"] = choice["resource"]
            s["startedAt"] = now
            s["heartbeatAt"] = now
            s.pop("waitingFor", None)
            _emit(doc, events, "station_activated", now, station=sid, resource=choice["resource"]["id"],
                  reason=choice["why"])
            return {"ok": True, "station": sid, "state": "active", "resource": choice["resource"],
                    "why": choice["why"]}
        return self._tx(op)

    def _live(self, doc):
        return [s for s in doc["stations"].values() if s["state"] in LIVE_STATES]

    def _select_resource(self, doc, s, prefer=None):
        """面向 8GB 单机与配额约束的资源/模型选择。

        顺序：容量槽 → 内存预算（配置预算与宿主实际可用取小）→ 授权来源、
        付费、配额池、能力匹配 → 代价最低（本地确定性能力优先于模型调用，
        免费优先，内存小优先）。不满足即等待，不降级越权。
        """
        lim = doc["limits"]
        g = doc["goals"][s["goalId"]]
        env = g["envelope"]
        live = [x for x in self._live(doc) if x["id"] != s["id"] and x["state"] != "waiting"]
        if len(live) >= lim["maxConcurrentStations"]:
            return {"ok": False, "reason": "capacity-slots-full", "live": len(live)}
        budget = min(lim["memoryBudgetMb"], env.get("memoryBudgetMb") or 10**9)
        used = sum(x.get("memoryMb", 0) for x in live)
        _, avail = host_memory()
        if used + s["memoryMb"] > budget:
            return {"ok": False, "reason": "memory-budget-exceeded", "usedMb": used, "budgetMb": budget}
        if avail is not None and s["memoryMb"] > max(0, avail - 512):
            return {"ok": False, "reason": "host-memory-low", "availableMb": avail}
        cands, rejected = [], []
        for r in doc["resources"]:
            why = self._resource_denial(doc, env, s, r)
            if why:
                rejected.append({"id": r.get("id"), "reason": why})
            else:
                cands.append(r)
        if not cands:
            return {"ok": False, "reason": "no-authorized-resource", "rejected": rejected}
        local = ("local-function", "local-process")
        def cost(r):
            return (0 if prefer and r["id"] == prefer else 1,
                    0 if r.get("kind") in local else 1,
                    0 if r.get("paid") is False else 1,
                    float(r.get("costMicros", 0)),
                    int(r.get("memoryMb", 0)),
                    r["id"])
        best = sorted(cands, key=cost)[0]
        why = ("local-deterministic" if best.get("kind") in local else "model-route") + \
              f"; candidates={len(cands)}; rejected={len(rejected)}"
        return {"ok": True, "resource": {k: best[k] for k in best if not k.startswith("_")}, "why": why}

    @staticmethod
    def _resource_denial(doc, env, s, r):
        if r.get("status", "ready") != "ready":
            return "not-ready"
        if r.get("paid") is True and not (doc["limits"]["allowPaid"] and env["allowPaid"]):
            return "paid-not-allowed"
        if type(r.get("paid")) is not bool:
            return "unknown-cost"
        if env["allowedSources"] and r.get("sourceId") not in env["allowedSources"] \
                and r.get("kind") not in ("local-function", "local-process"):
            return "source-not-authorized"
        if r.get("quotaPool") and r["quotaPool"] in (doc.get("blockedPools") or []):
            return "quota-blocked"
        if r.get("quotaRemaining") is not None and r["quotaRemaining"] <= 0:
            return "quota-exhausted"
        if not set(s.get("capabilities", [])) <= set(r.get("capabilities", [])):
            return "capability-missing"
        if int(r.get("memoryMb", 0)) > s["memoryMb"] * 4 and r.get("kind") not in ("local-function",):
            return "resource-too-heavy"
        return None

    # ---- process binding (真实本地执行者)
    def bind_process(self, sid, pid):
        def op(doc, events, now):
            s = self._station(doc, sid)
            if s["state"] != "active":
                raise OrgError("station-not-active", state=s["state"])
            if not pid_alive(pid):
                raise OrgError("pid-not-alive", pid=pid)
            s["pid"], s["pidStart"] = pid, proc_start_token(pid)
            s["heartbeatAt"] = now
            _emit(doc, events, "process_bound", now, station=sid, pid=pid)
            return {"ok": True, "station": sid, "pid": pid}
        return self._tx(op)

    def heartbeat(self, sid):
        def op(doc, events, now):
            s = self._station(doc, sid)
            if s["state"] not in LIVE_STATES:
                raise OrgError("station-not-live", state=s["state"])
            s["heartbeatAt"] = now
            return {"ok": True}
        return self._tx(op)

    # ---- ownership check used by executors before writing
    def _write_permission(self, doc, sid, path):
        s = self._station(doc, sid)
        p = _norm_path(path)
        if s["state"] != "active":
            return {"ok": False, "reason": "station-not-active", "state": s["state"]}
        if not any(p == o or p.startswith(o + "/") for o in s["owns"]):
            return {"ok": False, "reason": "not-owner", "path": p, "owns": s["owns"]}
        return {"ok": True, "path": p}

    def check_write(self, sid, path):
        return self._tx(lambda doc, events, now: self._write_permission(doc, sid, path))

    def check_station(self, goal_id, station_id, intent_generation, station_generation, paths):
        """同一锁内先回收再复核。纯检查不写账本，不缓存授权。"""
        with self.store.locked():
            doc = self.store.load()
            events = []
            if self._reap(doc, events, self.clock()):
                self.store.save(doc, events)
            goal = doc["goals"].get(goal_id)
            s = doc["stations"].get(station_id)
            if not (goal and s and s["goalId"] == goal_id
                    and type(intent_generation) is int and goal["intentGeneration"] == intent_generation
                    and type(station_generation) is int and s["generation"] == station_generation
                    and s["state"] == "active" and not s["staleIntent"] and s["resource"]
                    and isinstance(paths, (tuple, list)) and paths):
                return False
            # 复核已绑定资源。撤销、替换或封池后不可自动改派。
            resource = s["resource"]
            matches = [r for r in doc["resources"] if r["id"] == resource["id"]]
            if (len(matches) != 1 or {k: v for k, v in matches[0].items() if not k.startswith("_")} != resource
                    or self._resource_denial(doc, goal["envelope"], s, resource)):
                return False
            try:
                return all(self._write_permission(doc, station_id, p)["ok"] for p in paths)
            except OrgError:
                return False

    # ---- dynamic adjustment
    def adjust(self, sid, changes, reason=""):
        """调整职责、属主、依赖、授权席位；每次调整 generation+1 并留痕。"""
        def op(doc, events, now):
            s = self._station(doc, sid)
            if s["state"] in TERMINAL_STATES:
                raise OrgError("station-terminal", state=s["state"])
            if not isinstance(changes, dict):
                raise OrgError("invalid-changes")
            g = doc["goals"][s["goalId"]]
            before = {k: s.get(k) for k in ("responsibility", "owns", "authoritySeat", "actions",
                                             "capabilities", "memoryMb", "needs")}
            if "owns" in changes:
                new_owns = sorted({_norm_path(p) for p in changes["owns"]})
                env = g["envelope"]
                for p in new_owns:
                    if env["writeScopes"] and not any(p == x or p.startswith(x + "/") for x in env["writeScopes"]):
                        raise OrgError("owns-outside-write-scope", path=p)
                    if any(_overlap(p, f) for f in env["forbiddenPaths"]):
                        raise OrgError("owns-forbidden-path", path=p)
                    for o in doc["stations"].values():
                        if o["id"] == sid or o["state"] in TERMINAL_STATES:
                            continue
                        if any(_overlap(p, y) for y in o["owns"]):
                            raise OrgError("file-owner-clash", withStation=o["id"], path=p)
                s["owns"] = new_owns
            if "authoritySeat" in changes or "actions" in changes:
                seat = changes.get("authoritySeat", s["authoritySeat"])
                actions = changes.get("actions", s["actions"])
                if seat not in g["envelope"]["authoritySeats"]:
                    raise OrgError("authority-seat-outside-envelope", seat=seat)
                for a in actions:
                    if a not in g["envelope"]["allowedActions"]:
                        raise OrgError("action-outside-envelope", action=a)
                    author = None
                    if a in REVIEW_ACTIONS:
                        au = self._find_key(doc, s["goalId"], s.get("reviewOf"))
                        author = au["authoritySeat"] if au else None
                    if not formal_permits(seat, a, author_seat=author):
                        raise OrgError("formal-seat-does-not-permit", seat=seat, action=a)
                s["authoritySeat"], s["actions"] = seat, sorted(set(actions))
            for k in ("responsibility", "capabilities", "memoryMb", "needs"):
                if k in changes:
                    s[k] = changes[k]
            if "addDependsOn" in changes:
                for key in changes["addDependsOn"]:
                    dep = self._find_key(doc, s["goalId"], key)
                    if not dep or dep["id"] == sid:
                        raise OrgError("relation-unknown-station", key=key)
                    doc["relations"].append({"goalId": s["goalId"], "from": sid, "to": dep["id"],
                                             "kind": "depends_on", "note": "adjust", "at": now})
                rels = [{"from": r["from"], "to": r["to"], "kind": r["kind"]} for r in doc["relations"]]
                try:
                    self._check_relations([r for r in rels if r["kind"] in RELATIONS],
                                          set(doc["stations"]))
                except OrgError:
                    raise
            s["generation"] += 1
            s["history"].append({"at": now, "generation": s["generation"], "before": before,
                                 "reason": str(reason)[:300]})
            s["history"] = s["history"][-20:]
            _emit(doc, events, "station_adjusted", now, station=sid, generation=s["generation"],
                  changes=sorted(changes), reason=str(reason)[:300])
            return {"ok": True, "station": sid, "generation": s["generation"]}
        return self._tx(op)

    def resize(self, goal_id, add=None, remove=None, reason=""):
        """扩缩容：add 为新工位提案片段；remove 为工位 id 列表（撤销并回收）。"""
        added = {}
        if add:
            r = self.apply_proposal(goal_id, {"proposalId": "resize-" + _digest([add, time.time_ns()])[:10],
                                              "stations": add, "rationale": reason})
            if not r["ok"]:
                return r
            added = r["stations"]
        removed = {}
        for sid in remove or []:
            removed[sid] = self.retire(sid, "revoked", reason or "resize-down")
        return {"ok": all(v.get("ok") for v in removed.values()), "added": added, "removed": removed}

    # ---- shared board + context compilation

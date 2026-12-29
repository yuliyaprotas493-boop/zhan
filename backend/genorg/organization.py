"""E 阶段第 2 路：生成式组织编排器（Generative Organization Orchestrator）。

按真实职责拆分为：org_base（常量/校验/账本存储）、org_proposal（提案准入）、
org_scheduling（调度与资源）、org_lifecycle（共享板与生命周期）、org_handoff（接力与回收）。
本模块组装这些部分并保留事务入口；对外名称 GenerativeOrganization / OrgError 等保持不变。
"""
from __future__ import annotations

import sys
import time
import fcntl
import hashlib
import json
import os
import re
import signal
import sys
import time
from pathlib import Path

try:
    from .org_base import (  # noqa: F401
        DEFAULT_LIMITS,
        LIVE_STATES,
        OrgError,
        _Store,
        _emit,
        _id,
        _norm_path,
        _str,
        formal_seat_ids,
        pid_alive,
    )
except ImportError:  # 以顶层模块方式加载（runner / 测试把 genorg 目录加入 sys.path）
    from org_base import (  # noqa: F401
        DEFAULT_LIMITS,
        LIVE_STATES,
        OrgError,
        _Store,
        _emit,
        _id,
        _norm_path,
        _str,
        formal_seat_ids,
        pid_alive,
    )


try:
    from .org_proposal import ProposalMixin
    from .org_scheduling import SchedulingMixin
    from .org_lifecycle import LifecycleMixin
    from .org_handoff import HandoffMixin
except ImportError:
    from org_proposal import ProposalMixin
    from org_scheduling import SchedulingMixin
    from org_lifecycle import LifecycleMixin
    from org_handoff import HandoffMixin


class GenerativeOrganization(ProposalMixin, SchedulingMixin, LifecycleMixin, HandoffMixin):
    """按需生成、调整、交接与回收工位的确定性编排器。

    所有写操作在同一把 flock 下读-改-原子写；返回值为 JSON 可序列化 dict。
    """

    def __init__(self, state_dir, clock=time.time):
        self.store = _Store(state_dir)
        self.clock = clock

    # ---- generic transaction
    def _tx(self, fn, *, force_dead=False):
        with self.store.locked():
            doc = self.store.load()
            events = []
            now = self.clock()
            self._reap(doc, events, now, force_dead=force_dead)
            try:
                out = fn(doc, events, now)
            except OrgError as exc:
                # 拒绝也要保存顺带回收的结果，但不记录被拒操作本身为成功事件
                self.store.save(doc, events)
                return exc.as_dict()
            self.store.save(doc, events)
            return out

    # ---- limits / resources
    def configure(self, limits=None, resources=None, blocked_pools=None):
        def op(doc, events, now):
            if blocked_pools is not None:
                doc["blockedPools"] = list(blocked_pools)
            if limits:
                for k, v in limits.items():
                    if k not in DEFAULT_LIMITS:
                        raise OrgError("unknown-limit", key=k)
                    if k == "allowPaid":
                        if v is not False:
                            # 付费授权只能由所有者在既有预算机制中给出；本模块不放开
                            raise OrgError("paid-not-authorized-here")
                    elif not isinstance(v, int) or isinstance(v, bool) or v <= 0:
                        raise OrgError("invalid-limit", key=k)
                    doc["limits"][k] = v
            if resources is not None:
                if not isinstance(resources, list):
                    raise OrgError("invalid-resources")
                for r in resources:
                    if not isinstance(r, dict) or not _id(r.get("id")):
                        raise OrgError("invalid-resource")
                doc["resources"] = resources
            _emit(doc, events, "configured", now, limits=doc["limits"])
            return {"ok": True, "limits": doc["limits"], "resources": len(doc["resources"])}
        return self._tx(op)

    # ---- goal envelope (来自用户授权；组织提案不能扩大)
    def open_goal(self, goal_id, intent_generation, envelope):
        def op(doc, events, now):
            if not _id(goal_id) or not isinstance(intent_generation, int) or intent_generation < 1:
                raise OrgError("invalid-goal")
            env = self._check_envelope(envelope)
            g = doc["goals"].get(goal_id)
            if g:
                if intent_generation < g["intentGeneration"]:
                    raise OrgError("stale-intent-generation", current=g["intentGeneration"])
                if intent_generation == g["intentGeneration"]:
                    if g["envelope"] != env:
                        raise OrgError("envelope-change-needs-new-generation")
                    return {"ok": True, "goalId": goal_id, "unchanged": True}
                # 新意图代次：旧代次未终结工位标记 stale，由宿主决定交接或撤销
                for s in doc["stations"].values():
                    if s["goalId"] == goal_id and s["state"] in LIVE_STATES + ("proposed",):
                        s["staleIntent"] = True
                _emit(doc, events, "intent_generation_changed", now, goalId=goal_id,
                      **{"from": g["intentGeneration"], "to": intent_generation})
            doc["goals"][goal_id] = {"goalId": goal_id, "intentGeneration": intent_generation,
                                     "envelope": env, "openedAt": now,
                                     "proposals": (g or {}).get("proposals", [])}
            _emit(doc, events, "goal_opened", now, goalId=goal_id, intentGeneration=intent_generation)
            return {"ok": True, "goalId": goal_id, "intentGeneration": intent_generation}
        return self._tx(op)

    def _check_envelope(self, env):
        if not isinstance(env, dict):
            raise OrgError("invalid-envelope")
        seats = env.get("authoritySeats")
        actions = env.get("allowedActions")
        if not isinstance(seats, list) or not seats or not all(s in formal_seat_ids() for s in seats):
            raise OrgError("envelope-needs-formal-authority-seats")
        if not isinstance(actions, list) or not actions or not all(_str(a, 60) for a in actions):
            raise OrgError("envelope-needs-allowed-actions")
        scopes = env.get("writeScopes", [])
        if not isinstance(scopes, list):
            raise OrgError("invalid-write-scopes")
        out = {
            "authoritySeats": sorted(set(seats)),
            "allowedActions": sorted(set(actions)),
            "writeScopes": sorted({_norm_path(p) for p in scopes}),
            "forbiddenPaths": sorted({_norm_path(p) for p in env.get("forbiddenPaths", [])}),
            "allowedSources": sorted(set(env.get("allowedSources", []))) if env.get("allowedSources") else None,
            "maxStations": env.get("maxStations"),
            "memoryBudgetMb": env.get("memoryBudgetMb"),
            "allowPaid": False,
        }
        for k in ("maxStations", "memoryBudgetMb"):
            if out[k] is not None and (not isinstance(out[k], int) or out[k] <= 0):
                raise OrgError("invalid-envelope", key=k)
        if env.get("allowPaid"):
            raise OrgError("paid-not-authorized-here")
        return out

    # ---- proposal: 模型生成的组织结构（候选），宿主确定性核验后才落地

#!/usr/bin/env python3
"""Authorized model resource routing over the existing ACP transport.

ACP v1 session config contract: agentclientprotocol/agent-client-protocol
2624ef67b53d50f4802a8a41b303b93501d45ed5, docs/protocol/v1/session-config-options.mdx.
No SDK fork, no new model gateway. Local operator config is the authority for
funding and capability allowlists; ACP metadata is NOT a quota/billing proof.
This entry point is for bounded text calls, not a substitute for engineering
agents' tool/approval runtime. A sent prompt is never replayed automatically.

选择判定单源为 Rust ``console-core model-resources-check --stdin``
(backend/core-rust/src/model_resources.rs, 加速Rust17-A):
goal_funding_allowed/goal_bindings (席位/通道/额度选择) 与
option_values/find_option/confirm (ACP option 选择) 判定都在
Rust。Python 薄壳只提取事实并保 oracle 访问/短路顺序:
source/binding/option 的 .get 与下标访问、KeyError/
AttributeError/TypeError 原样传播在提取阶段发生; funding 只
送类别、allow 只送 is-True 布尔、quotaProvider 只送真值布尔
(短路未访问送 null), option value/id/currentValue 正文不入
stdin (value 只送 sha256+string 布尔, category/current 相等
只送布尔), env 仅 PATH。原判定留 *_python 作 oracle/回滚
(显式 MODEL_RESOURCES_RUST_CHECK=0 纯 Python 降级非等价明
标, 只许限时应急, 恢复后立即切回, 先 cargo build
--release)。fail-closed: 二进制缺失/超时/畸形/假 verdict 护
栏拒绝时 funding/confirm 返回 False、bindings/option_values
返回 []、find_option 返回 None 并记 LAST_RUST_ERROR, 不选未
授权路由不造绿。假 verdict 护栏: verdict 须与全部单事实类
别一致 (guard 只拒不放行, 放行仍须 Rust verdict); 语义级假
verdict 属二进制信任边界, 不宣称全拦。未迁明标: source_index
注册表校验、quota_delay、effort 档位选择 (bind/transport 耦
合 session/IO)、string/identifier 等事实谓词、全部 IO/锁/
模型回调留 Python。编码残余同既有判定核: 子类与基类不可区
分、dict 子类 .get 副作用只提取一次 (oracle funding 读两
次)、confirm 非 str 或 str 子类自定义相等; 孤立代理 value
以 surrogatepass 哈希区分不入正文。
全量矩阵 scripts/matrix-model-resources.py (CI 跑 --quick)。
"""
from __future__ import annotations

import bot_continuity as continuity
import acp_conversation_store as conversation_store
import acp_images
import ag_ui
import spend_account
import spend_intent
import pool_capacity
import worker_memory
import argparse
import contextlib
from durable_files import atomic_json, lock
import capacity_slots
import receipt_recovery
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from acp_reuse import close_discarded, connect, reuse_key

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import organization as org
import quota_evidence as qe

ADAPTERS = {"ag-ui": "AG-UI", "opencode": "OpenCode", "codex": "Codex", "claude": "Claude Code",
            "gemini": "Gemini CLI", "qoder-cn": "Qoder CN", "mcode": "MiniMax mcode",
            "agy": "Antigravity"}
# Adapter family guards: reject other families' models at registration.
ADAPTER_MODEL_PREFIX = {"agy": "gemini-", "mcode": "minimax/MiniMax-"}
ID = re.compile(r"[A-Za-z0-9_.-]{1,100}\Z")
EFFORT_IDS = {"thought_level", "reasoning_effort", "effort", "thinking"}
LIMIT_CODES = {"rate_limit_exceeded", "insufficient_quota", "quota_exceeded", "free_usage_limit"}


def string(v):
    return isinstance(v, str) and bool(v.strip())


def identifier(v):
    return isinstance(v, str) and bool(ID.fullmatch(v))


def ordered_strings(values):
    return isinstance(values, list) and bool(values) and all(string(v) for v in values) and len(set(values)) == len(values)


def source_index(raw):
    """Reject ambiguous identities rather than pretend two aliases are two accounts."""
    if not isinstance(raw, dict) or raw.get("version") != 1 or set(raw) != {"version", "sources"} or not isinstance(raw["sources"], list):
        raise ValueError("invalid model-sources schema")
    index, adapter_models = {}, set()
    provider_pools, pool_providers = {}, {}
    for s in raw["sources"]:
        keys = {"id", "adapter", "platform", "quotaPool", "funding", "models"}
        if not isinstance(s, dict) or not keys <= set(s) <= keys | {"quotaProvider"} or not identifier(s["id"]) or not identifier(s["quotaPool"]):
            raise ValueError("invalid model source")
        if s["id"] in index or not string(s["adapter"]) or s["adapter"] not in ADAPTERS or ADAPTERS[s["adapter"]] != s["platform"]:
            raise ValueError("duplicate source or unsupported platform/adapter")
        if s["funding"] not in ("free", "subscription", "metered") or not isinstance(s["models"], list):
            raise ValueError("invalid funding or model list")
        # Optional trusted account association; provider label alone is not proof.
        if "quotaProvider" in s:
            provider, pool = s["quotaProvider"], s["quotaPool"]
            if not identifier(provider):
                raise ValueError("invalid quota provider association")
            if provider_pools.setdefault(provider, pool) != pool or pool_providers.setdefault(pool, provider) != provider:
                raise ValueError("ambiguous quota provider/pool association")
        models = {}
        for m in s["models"]:
            if not isinstance(m, dict) or set(m) != {"id", "effortOrder", "capabilities"} or not string(m["id"]):
                raise ValueError("invalid authorized model")
            if not ordered_strings(m["effortOrder"]) or not ordered_strings(m["capabilities"]) or "text" not in m["capabilities"]:
                raise ValueError("model requires explicit native effort order and text capability")
            prefix = ADAPTER_MODEL_PREFIX.get(s["adapter"])
            if prefix:
                # startswith alone admits the bare prefix ("gemini-",
                # "minimax/MiniMax-") and whitespace-padded ids
                # ("minimax/MiniMax-M1 ", "gemini- "), which name no real
                # model and would corrupt family/quota accounting. Require
                # a non-empty suffix and no whitespace/control/format
                # characters anywhere in the id (isprintable excludes
                # zero-width and direction controls that isspace misses).
                suffix = m["id"][len(prefix):] if m["id"].startswith(prefix) else ""
                if not suffix or any(c.isspace() or not c.isprintable() for c in m["id"]):
                    raise ValueError("model family not authorized for adapter")
            identity = (s["adapter"], m["id"])
            if identity in adapter_models:
                raise ValueError("adapter/model aliases cannot identify distinct real credentials")
            adapter_models.add(identity)
            models[m["id"]] = m
        if s["adapter"] == "ag-ui" and (len(models) != 1 or any(
                m["effortOrder"] != ["default"] or m["capabilities"] != ["text"] for m in models.values())):
            raise ValueError("AG-UI requires one fixed text route and default effort")
        index[s["id"]] = {**s, "models": models}
    for source in index.values():
        # All aliases of a declared pool must share the same quota gate.
        provider = pool_providers.get(source["quotaPool"])
        if provider:
            source["quotaProvider"] = provider
    return index


class PreflightError(Exception):
    def __init__(self, stage, error=None):
        super().__init__(stage)
        self.stage, self.error = stage, error


def result_of(reply, stage):
    if not isinstance(reply, dict) or "error" in reply or not isinstance(reply.get("result"), dict):
        raise PreflightError(stage, reply.get("error") if isinstance(reply, dict) else None)
    return reply["result"]


def quota_delay(error):
    """Use structured error evidence only; never search generated model text."""
    if not isinstance(error, dict):
        return None
    data = error.get("data") if isinstance(error.get("data"), dict) else {}
    if (error.get("code") not in (429, *LIMIT_CODES) and data.get("status") != 429
            and not (isinstance(data.get("code"), str) and data["code"] in LIMIT_CODES)):
        return None
    value = data.get("retryAfterSeconds")
    return max(1, min(86400, float(value))) if type(value) in (int, float) and 0 < value < float("inf") else 300


def _option_values_python(option):
    if not isinstance(option, dict) or option.get("type", "select") != "select":
        return []
    options = option.get("options")
    if not isinstance(options, list):
        return []
    vals = []
    for entry in options:
        group = entry.get("options") if isinstance(entry, dict) else None
        for item in group if isinstance(group, list) else [entry]:
            v = item.get("value") if isinstance(item, dict) else item
            if not string(v):
                return []
            vals.append(v)
    return vals if len(vals) == len(set(vals)) else []


def _find_option_python(options, category, ids):
    if not isinstance(options, list):
        return None
    candidates = [o for o in options if isinstance(o, dict) and string(o.get("id"))
                  and (o.get("category") == category or o["id"] in ids)]
    return candidates[0] if len(candidates) == 1 else None


def model_option(options):
    return find_option(options, "model", {"model"})


def effort_option(options):
    return find_option(options, "thought_level", EFFORT_IDS)


def _confirm_python(options, get_option, value):
    option = get_option(options)
    return bool(option and option.get("currentValue") == value and value in _option_values_python(option))


# ---- Rust 单判定薄壳（加速Rust17-A，工部施工） ----
LAST_RUST_ERROR = None
_RUST_TIMEOUT_SEC = 2


class _RustUnavailable(Exception):
    pass


def _rust_disabled():
    """回滚开关动态读 env（免重启）；=0 时纯 Python 降级非等价明标。"""
    return os.environ.get("MODEL_RESOURCES_RUST_CHECK", "").strip() == "0"


def _judge(case, guard):
    """单 case Rust 判定；故障/假 verdict 抛
    _RustUnavailable（调用方按件收敛 fail-closed）。"""
    result = org.core_decisions.judge(org._console_core_bin(), "model-resources", case,
                                      (), _RUST_TIMEOUT_SEC, _RustUnavailable)
    if result.get("status") != "ok" or not isinstance(result.get("value"), str):
        raise _RustUnavailable("invalid model-resources result")
    verdict = result["value"]
    guard(verdict)
    return verdict


def _funding_fact(source, allow_subscription):
    """按 oracle 短路顺序提取 funding 事实：free 立即真不访问
    quotaProvider；allow 非 True 或 funding 非 subscription
    亦不访问（送 null）。source.get 异常原样传播。"""
    funding = source.get("funding")
    allow = allow_subscription is True
    # oracle 短路: allow 非 True 时根本不比 subscription
    # (funding 自定义 __eq__ 比 subscription 抛错时 allow=False
    # 须返 False 不抛, allow=True 与 oracle 同抛)。
    kind = ("free" if funding == "free"
            else "subscription" if allow and funding == "subscription"
            else "other")
    quota = (bool(source.get("quotaProvider"))
             if kind == "subscription" else None)
    return {"fundingKind": kind, "allowIsTrue": allow, "quotaTruthy": quota}


def _funding_expected(fact):
    return (fact["fundingKind"] == "free"
            or (fact["fundingKind"] == "subscription"
                and fact["allowIsTrue"] and fact["quotaTruthy"] is True))


def _hash(value):
    return hashlib.sha256(
        value.encode("utf-8", "surrogatepass")).hexdigest()


def _option_values_facts(option):
    """按 oracle 顺序提取 option_values 事实 + 原值表：首个
    非法 item 后停止提取（oracle 短路返 []）。value 正文不入
    事实，只送 string 布尔与 sha256。"""
    if not isinstance(option, dict):
        return {"shape": "not_dict", "items": []}, []
    if option.get("type", "select") != "select":
        return {"shape": "type_not_select", "items": []}, []
    options = option.get("options")
    if not isinstance(options, list):
        return {"shape": "options_not_list", "items": []}, []
    items, vals = [], []
    for entry in options:
        group = entry.get("options") if isinstance(entry, dict) else None
        for item in group if isinstance(group, list) else [entry]:
            v = item.get("value") if isinstance(item, dict) else item
            if not string(v):
                items.append({"string": False, "hash": None})
                return {"shape": "ok", "items": items}, vals
            items.append({"string": True, "hash": _hash(v)})
            vals.append(v)
    return {"shape": "ok", "items": items}, vals


def _option_values_expected(fact):
    if fact["shape"] != "ok":
        return False
    hashes = []
    for item in fact["items"]:
        if not item["string"] or item["hash"] in hashes:
            return False
        hashes.append(item["hash"])
    return True


def option_values(option):
    """Rust 单判定；判定故障 fail-closed 返回 []。回滚
    MODEL_RESOURCES_RUST_CHECK=0 纯 Python 降级非等价。"""
    global LAST_RUST_ERROR
    if _rust_disabled():
        return _option_values_python(option)
    fact, vals = _option_values_facts(option)
    expected = "values" if _option_values_expected(fact) else "empty"

    def guard(verdict):
        if verdict != expected:
            raise _RustUnavailable(
                "malformed_result: option_values verdict contradicts facts")

    try:
        verdict = _judge({"kind": "option_values", **fact}, guard)
    except _RustUnavailable as exc:
        LAST_RUST_ERROR = str(exc)
        return []
    LAST_RUST_ERROR = None
    return vals if verdict == "values" else []


def find_option(options, category, ids):
    """Rust 单判定；判定故障 fail-closed 返回 None。回滚
    MODEL_RESOURCES_RUST_CHECK=0 纯 Python 降级非等价。"""
    global LAST_RUST_ERROR
    if _rust_disabled():
        return _find_option_python(options, category, ids)
    if not isinstance(options, list):
        fact = {"kind": "find_option", "isList": False, "items": []}
        expected = "none"
    else:
        items = []
        for o in options:
            is_dict = isinstance(o, dict)
            id_string = bool(is_dict and string(o.get("id")))
            # oracle 短路：id 非 string 不查 category；category
            # 匹配不查 ids 成员（ids 异常只在确需查时传播）。
            category_match = (bool(o.get("category") == category)
                              if id_string else None)
            id_in_ids = (bool(o["id"] in ids)
                         if id_string and not category_match else None)
            items.append({"isDict": is_dict, "idString": id_string,
                          "categoryMatch": category_match,
                          "idInIds": id_in_ids})
        fact = {"kind": "find_option", "isList": True, "items": items}
        candidates = [i for i, it in enumerate(items)
                      if it["isDict"] and it["idString"]
                      and (it["categoryMatch"] or it["idInIds"])]
        expected = (f"index:{candidates[0]}"
                    if len(candidates) == 1 else "none")

    def guard(verdict):
        if verdict != expected:
            raise _RustUnavailable(
                "malformed_result: find_option verdict contradicts facts")

    try:
        verdict = _judge(fact, guard)
    except _RustUnavailable as exc:
        LAST_RUST_ERROR = str(exc)
        return None
    LAST_RUST_ERROR = None
    return options[int(verdict.split(":", 1)[1])] \
        if verdict.startswith("index:") else None


def confirm(options, get_option, value):
    """Rust 单判定；get_option/currentValue 访问留薄壳保 oracle
    短路与异常顺序，判定故障 fail-closed 返回 False。回滚
    MODEL_RESOURCES_RUST_CHECK=0 纯 Python 降级非等价。"""
    global LAST_RUST_ERROR
    if _rust_disabled():
        return _confirm_python(options, get_option, value)
    option = get_option(options)
    nested_error = LAST_RUST_ERROR
    if not option:
        fact = {"kind": "confirm", "optionTruthy": False,
                "currentEquals": None, "valueHash": None, "values": None}
        expected = "false"
    else:
        current_equals = bool(option.get("currentValue") == value)
        if not current_equals:
            fact = {"kind": "confirm", "optionTruthy": True,
                    "currentEquals": False, "valueHash": None,
                    "values": None}
            expected = "false"
        else:
            values_fact, vals = _option_values_facts(option)
            fact = {"kind": "confirm", "optionTruthy": True,
                    "currentEquals": True,
                    "valueHash": _hash(value) if isinstance(value, str)
                    else None,
                    "values": values_fact}
            expected = ("true" if _option_values_expected(values_fact)
                        and value in vals else "false")

    def guard(verdict):
        if verdict != expected:
            raise _RustUnavailable(
                "malformed_result: confirm verdict contradicts facts")

    try:
        verdict = _judge(fact, guard)
    except _RustUnavailable as exc:
        LAST_RUST_ERROR = str(exc)
        return False
    # get_option 内层判定故障（如 find_option fail-closed 返
    # None）不被本层成功清掉，保留故障明标。
    LAST_RUST_ERROR = nested_error
    return verdict == "true"


class BoundSession:
    def __init__(self, client, cwd, timeout=30):
        self.client, self.cwd, self.timeout = client, cwd, timeout
        self.sid, self.options, self.allowed_efforts, self.locked_effort = None, [], [], None
        self.resume_supported = False
        self.image_supported = False

    def open(self, *, session_id=None, require_resume=False, require_image=False):
        init = result_of(self.client.call("initialize", {"protocolVersion": 1,
            "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
            "clientInfo": {"name": "console-model-resources", "version": "1.0"}}, self.timeout), "initialize")
        if init.get("protocolVersion") != 1:
            raise PreflightError("protocol_version")
        agent_capabilities = init.get("agentCapabilities")
        session_capabilities = agent_capabilities.get("sessionCapabilities") if isinstance(agent_capabilities, dict) else None
        self.resume_supported = isinstance(session_capabilities, dict) and isinstance(session_capabilities.get("resume"), dict)
        prompt_capabilities = agent_capabilities.get("promptCapabilities") if isinstance(agent_capabilities, dict) else None
        self.image_supported = isinstance(prompt_capabilities, dict) and prompt_capabilities.get("image") is True
        if require_image and not self.image_supported:
            raise PreflightError("image_prompt_unsupported")
        if session_id is not None:
            if not self.resume_supported:
                raise PreflightError("session_resume_unsupported")
            self.sid = conversation_store._safe_session_id(session_id)
            self.client.bound_session_id = self.sid
            if hasattr(self.client, "text_parts"):
                self.client.text_parts.clear()
            if hasattr(self.client, "updates"):
                self.client.updates.clear()
            res = result_of(self.client.call("session/resume", {"sessionId": self.sid,
                "cwd": self.cwd, "mcpServers": []}, self.timeout), "session/resume")
            if res.get("sessionId", self.sid) != self.sid:
                raise PreflightError("session_id_mismatch")
            self.options = res.get("configOptions")
        else:
            if require_resume and not self.resume_supported:
                raise PreflightError("session_resume_unsupported")
            res = result_of(self.client.call("session/new", {"cwd": self.cwd, "mcpServers": []}, self.timeout), "session/new")
            self.sid, self.options = res.get("sessionId"), res.get("configOptions")
        if not string(self.sid):
            raise PreflightError("session_id_missing")
        self.client.bound_session_id = self.sid
        return self

    def set(self, get_option, target):
        option = get_option(self.options)
        if not option or target not in option_values(option):
            raise PreflightError("option_not_supported")
        if option.get("currentValue") != target:
            res = result_of(self.client.call("session/set_config_option", {"sessionId": self.sid,
                "configId": option["id"], "value": target}, self.timeout), "set_config_option")
            self.options = res.get("configOptions")
        if not confirm(self.options, get_option, target):
            raise PreflightError("config_not_confirmed")

    def bind(self, binding, policy, effort):
        self.set(model_option, binding["model"])
        observed = option_values(effort_option(self.options))
        order = policy["effortOrder"]
        # ACP does not define an ascending order for thought-level values.
        # Never infer it from display labels or option position.
        if set(observed) != set(order):
            raise PreflightError("effort_order_unverified")
        try:
            lo, hi = order.index(binding["minEffort"]), order.index(binding["maxEffort"])
        except ValueError:
            raise PreflightError("effort_bounds_unavailable") from None
        if lo > hi:
            raise PreflightError("effort_bounds_reversed")
        allowed = order[lo:hi+1]
        level = allowed[0] if effort == "min" else allowed[-1] if effort == "max" else effort
        if level not in allowed:
            raise PreflightError("effort_outside_bounds")
        self.set(effort_option, level)
        self.allowed_efforts = allowed
        self.locked_effort = level  # locked
        if not confirm(self.options, model_option, binding["model"]):
            raise PreflightError("model_changed_with_effort")
        return level


def open_client(source, cwd):
    # Existing host ACP adapters supply their own authenticated process.
    # No arbitrary command, URL, credentials, or auto-login in source config.
    if source["adapter"] == "ag-ui":
        try:
            return ag_ui.Client(source)
        except (OSError, KeyError, TypeError, ValueError, AttributeError, RecursionError):
            raise PreflightError("ag_ui_route_unavailable") from None
    if source["adapter"] == "codex":
        from dispatch_routes import codex_route
        if not codex_route():
            raise PreflightError("codex_gateway_unverified")
    import acp_client
    provider = next((p for p in acp_client.providers() if p.name == source["adapter"]), None)
    if provider is None or not provider.argv or not provider.argv[0]:
        raise PreflightError("adapter_unavailable")
    return acp_client.AcpClient(provider.argv, provider.env, cwd)


def discover(index, factory=open_client):
    """Real no-prompt model discovery. Expose configuration, not fake availability."""
    rows = []
    for source in index.values():
        row = {"sourceId": source["id"], "platform": source["platform"], "funding": source["funding"],
               "quotaPool": source["quotaPool"], "status": "unverified", "models": []}
        client = None
        try:
            with tempfile.TemporaryDirectory(prefix="console-acp-discovery-") as cwd:
                client = factory(source, cwd)
                if source["adapter"] == "ag-ui":
                    row["status"] = "endpoint_configured"
                    rows.append(row)
                    continue
                session = BoundSession(client, cwd).open()
                ids = option_values(model_option(session.options))
                row["models"] = [{"id": m, "authorized": m in source["models"]} for m in ids]
                row["status"] = "configuration_read" if ids else "model_selector_unavailable"
                for m in row["models"]:
                    if not m["authorized"]:
                        continue
                    try:
                        session.set(model_option, m["id"])
                        levels = option_values(effort_option(session.options))
                        order = source["models"][m["id"]]["effortOrder"]
                        m.update(effortLevels=levels, effortOrderVerified=bool(levels) and set(levels) == set(order))
                    except PreflightError as exc:
                        m["status"] = exc.stage
        except PreflightError as exc:
            row["status"] = exc.stage
        except (OSError, ValueError):
            row["status"] = "adapter_error"
        finally:
            if client is not None:
                close_discarded(client)
        rows.append(row)
    return {"schema": "console-model-resources/v1", "generatedAt": time.time(), "sources": rows,
            "billingVerified": False, "promptVerified": False}


@contextlib.contextmanager
def agent_capacity(root, agent, limit, *, group=None):
    """Local temporary text Agent capacity, shared by cooperating processes.

    Count every occupied slot, including slots above a newly lowered limit.
    A slot is an OS lock, not evidence that a model is working. No live roster
    or task-completion claim is made from these locks.
    """
    if limit == 0:
        yield False
        return
    directory = Path(root) / "agent-capacity"
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(lock(directory / ("agent-" + agent + ".lock"), nonblocking=True))
        except BlockingIOError:
            yield False
            return
        yield capacity_slots.acquire(directory, held, limit, group=group)


def _goal_funding_allowed_python(source, allow_subscription):
    """A new autonomous goal may only use an existing mapped subscription.
    Legacy direct calls retain their separate explicit funding policy.
    """
    return (source.get("funding") == "free" or
            (allow_subscription is True and source.get("funding") == "subscription"
             and bool(source.get("quotaProvider"))))


def _goal_bindings_python(bindings, index, allow_subscription):
    return [b for b in bindings if _goal_funding_allowed_python(index.get(b["sourceId"], {}), allow_subscription)]


def goal_funding_allowed(source, allow_subscription):
    """A new autonomous goal may only use an existing mapped subscription.
    Legacy direct calls retain their separate explicit funding policy.

    Rust 单判定；判定故障 fail-closed 返回 False（不选未授权
    路由）。回滚 MODEL_RESOURCES_RUST_CHECK=0 纯 Python 降级
    非等价。"""
    global LAST_RUST_ERROR
    if _rust_disabled():
        return _goal_funding_allowed_python(source, allow_subscription)
    fact = _funding_fact(source, allow_subscription)
    expected = "true" if _funding_expected(fact) else "false"

    def guard(verdict):
        if verdict != expected:
            raise _RustUnavailable(
                "malformed_result: funding verdict contradicts facts")

    try:
        verdict = _judge({"kind": "funding", **fact}, guard)
    except _RustUnavailable as exc:
        LAST_RUST_ERROR = str(exc)
        return False
    LAST_RUST_ERROR = None
    return verdict == "true"


def goal_bindings(bindings, index, allow_subscription):
    """Rust 单判定（一次 spawn 判全表）；binding/source 访问
    顺序与 oracle 逐项一致，KeyError/AttributeError 原样传
    播；判定故障 fail-closed 返回 []。回滚
    MODEL_RESOURCES_RUST_CHECK=0 纯 Python 降级非等价。"""
    global LAST_RUST_ERROR
    if _rust_disabled():
        return _goal_bindings_python(bindings, index, allow_subscription)
    rows, facts = [], []
    for b in bindings:
        source = index.get(b["sourceId"], {})
        facts.append(_funding_fact(source, allow_subscription))
        rows.append(b)
    expected = "indices:" + ",".join(
        str(i) for i, f in enumerate(facts) if _funding_expected(f))

    def guard(verdict):
        if verdict != expected:
            raise _RustUnavailable(
                "malformed_result: bindings verdict contradicts facts")

    try:
        verdict = _judge({"kind": "bindings", "items": facts}, guard)
    except _RustUnavailable as exc:
        LAST_RUST_ERROR = str(exc)
        return []
    LAST_RUST_ERROR = None
    picked = verdict.split(":", 1)[1]
    return [rows[int(i)] for i in picked.split(",")] if picked else []


def goal_quota_wait(root, index, bindings, allow_subscription, spend_scope=None):
    """Conclusive no-send preflight: don't claim a goal solely to wait on quota.
    This is a hint only; run_bound independently rechecks before sending.
    """
    eligible = goal_bindings(bindings, index, allow_subscription)
    if not eligible:
        return "no_authorized_route"
    eligible, wait = spend_account.candidates(root, eligible, index, scope=spend_scope)
    if wait:
        return wait
    mapped = [b for b in eligible if index[b["sourceId"]].get("quotaProvider")]
    if any(not index[b["sourceId"]].get("quotaProvider") and index[b["sourceId"]]["funding"] == "free" for b in eligible):
        return None  # a free candidate can still be tried without a quota API
    if not mapped:
        return None
    quota = qe.read_json(Path(root) / "quota-live.json")
    if all(qe.route_evidence(quota, index[b["sourceId"]]["quotaProvider"], b["model"])["status"] != "quota_ok"
           for b in mapped):
        return "no_verified_quota_route"
    return None


def transport_candidates(bindings, index, effort, native_only=False, review=False):
    """Preserve member order. Prefer the same authorized member over AG-UI."""
    for binding in bindings:
        source = index.get(binding["sourceId"])
        if (source and not native_only and source["adapter"] != "ag-ui"
                and os.environ.get("CONSOLE_AG_UI_ROUTES_FILE")):
            try:
                order = source["models"][binding["model"]]["effortOrder"]
                lo, hi = order.index(binding["minEffort"]), order.index(binding["maxEffort"])
                level = order[lo] if effort == "min" else order[hi] if effort == "max" else effort
                eligible = level in order[lo:hi+1]
                if eligible:
                    route = ag_ui.host_route(source, binding["model"], level)
                    eligible = not review or route.get("reportsModel") is True
            except (OSError, KeyError, ValueError, TypeError, RecursionError):
                eligible = False  # Bridge unavailable. Keep the authorized native route.
            if eligible:
                yield binding, level
        yield binding, None


def _send(client, external, session, prompt, prompt_blocks, attempt):
    started = time.monotonic()
    if external:
        reply = client.send(prompt, 250 if getattr(client,"local_cpu",False) is True else 180)
        attempt["modelVerified"] = client.model_confirmed
        if getattr(client, "failure", None):
            attempt["reason"] = client.failure
    else:
        reply = client.call("session/prompt", {"sessionId": session.sid,
            "prompt": prompt_blocks}, 180)
    attempt["elapsedMs"] = int((time.monotonic() - started) * 1000)
    return reply


def run_bound(root, index, bindings, invocation, prompt, *, seat, action, author=None,
              effort="min", allow_subscription=False, required=("text",), factory=open_client, now=time.time,
              temporary=None, capacity=None, before_prompt=None, cancel_check=None, worker_id=None, conversation_id=None,
              images=(), dispatch_generation=None, spend_scope=None, admission=None, require_receipt=False,
              prior_guard=None):
    """One prompt. For retries require a receipt under lock. Reconcile before changing IDs."""
    if not identifier(invocation) or not string(prompt) or not org.permits(seat, action, author_seat=author):
        raise ValueError("invalid invocation or role action")
    if temporary is not None:
        if (not isinstance(temporary, dict) or set(temporary) != {"agent", "task"}
                or not all(identifier(v) for v in temporary.values())
                or (seat, action) not in {("muse.1", "delegate"), ("shangshu.1", "dispatch")}
                or type(capacity) is not int or not 0 <= capacity <= 50):
            raise ValueError("invalid temporary Agent delegation")
    elif capacity is not None:
        raise ValueError("capacity is only for temporary Agents")
    if conversation_id is not None and (not identifier(conversation_id) or temporary is not None or len(bindings) != 1):
        raise ValueError("ACP conversation requires one explicitly selected source and no temporary Agent")
    if cancel_check is not None and not callable(cancel_check):
        raise ValueError("cancel_check must be callable")
    try:
        images = acp_images.validate_images(images)
    except acp_images.ImageInputError as exc:
        raise ValueError("invalid image input") from exc
    required_values = tuple(required) if isinstance(required, (tuple, list, set, frozenset)) else ()
    requirements = set(required_values)
    if (len(requirements) != len(required_values) or not requirements <= {"text", "image"}
            or "text" not in requirements or bool(images) != ("image" in requirements)):
        raise ValueError("run-text only supports explicitly authorized text and image input")
    org.validate_bindings(bindings)
    root = Path(root)
    receipt_path = root / "resource-receipts" / (invocation + ".json")
    inputs = [seat, action, author, prompt, sorted(requirements), effort, allow_subscription]
    if images:
        inputs.append({"images": [image.fingerprint() for image in images]})
    if temporary is not None:
        inputs.append(temporary)
    if conversation_id is not None:
        inputs.append({"conversationId": conversation_id, "sourceId": bindings[0]["sourceId"],
                       "binding": bindings[0]})
    fingerprint = hashlib.sha256(json.dumps(inputs, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    with lock(receipt_path.with_suffix(".lock")):
        if receipt_path.exists():
            rec = receipt_recovery.read_prior(receipt_path, fingerprint, prior_guard, atomic_json)
            if rec.get("state") != "resource_waiting":
                return spend_intent.replay(root, rec, spend_scope)
            if rec.get("action", action) != action or not receipt_recovery.retry_safe(rec, invocation, seat):
                rec.update(state="needs_review", recoveryReason="prior_send_unverified")
                atomic_json(receipt_path, rec)
                return rec
        elif require_receipt:
            return {"invocation": invocation, "seat": seat, "state": "missing_receipt"}
        else:
            rec = {"invocation": invocation, "fingerprint": fingerprint, "seat": seat,
                   "state": "resource_waiting", "action": action, "attempts": []}
        rec["state"] = "resource_waiting"
        probe = invocation.startswith("probe-")
        if probe:
            rec["purpose"] = "route_probe"
        if temporary is not None:
            rec["temporary"] = temporary
        if worker_id:
            rec["departmentWorker"] = worker_id
            rec["department"] = org.SEATS[seat][0]
        rec.pop("waitingReason", None)
        atomic_json(receipt_path, rec)

        def cancellation_status():
            if cancel_check is None:
                return False, False
            try:
                result = cancel_check()
            except Exception:
                return True, True
            if type(result) is not bool:
                return True, True
            return result, False

        def record_cancellation(phase, *, protocol_cancel_sent=False,
                                protocol_cancel_error=None, state_check_failed=False):
            rec["state"] = "needs_review"
            rec["cancellation"] = {"phase": phase,
                                   "protocolCancelSent": protocol_cancel_sent is True,
                                   "providerStopVerified": False}
            if protocol_cancel_error:
                rec["cancellation"]["protocolCancelError"] = protocol_cancel_error
            if state_check_failed:
                rec["cancellation"]["reason"] = "cancel_state_unavailable"
            rec.pop("output", None)
            if rec.get("attempts"):
                rec["attempts"][-1].update(
                    state="cancel_requested",
                    protocolCancelSent=protocol_cancel_sent is True,
                    providerStopVerified=False)
            atomic_json(receipt_path, rec)
            return rec

        cancelled, state_check_failed = cancellation_status()
        if cancelled:
            return record_cancellation("before_provider", state_check_failed=state_check_failed)
        slot = agent_capacity(root, temporary["agent"], capacity) if temporary is not None else contextlib.nullcontext(True)
        with slot as acquired:
            if not acquired:
                rec["waitingReason"] = "agent_capacity"
                atomic_json(receipt_path, rec)
                return rec
            quota_gated = any(index.get(b["sourceId"], {}).get("quotaProvider") for b in bindings)
            bindings, wait = spend_account.candidates(root, bindings, index, invocation, spend_scope)
            if wait:
                if wait == "reservation_exists":
                    rec.update(state="needs_review", recoveryReason="previous_prompt_outcome_unknown")
                else:
                    rec["waitingReason"] = wait
                atomic_json(receipt_path, rec)
                return rec
            if not probe and temporary is None and not worker_id and len(bindings) > 1:
                bindings = continuity.prefer_healthy(root, seat, bindings, index, now)
            candidates = transport_candidates(bindings, index, effort, bool(images or conversation_id),
                                              action in ("review", "reject", "verify", "compliance"))
            for binding, bridge_level in candidates:
                cancelled, state_check_failed = cancellation_status()
                if cancelled:
                    return record_cancellation("before_provider", state_check_failed=state_check_failed)
                source = index.get(binding["sourceId"])
                if not source or source["platform"] != binding["platform"]:
                    continue
                if quota_gated and not source.get("quotaProvider") and source["funding"] != "free":
                    rec["waitingReason"] = "quota_unmapped"
                    continue
                policy = source["models"].get(binding["model"])
                if not policy:
                    continue
                if not requirements <= set(policy["capabilities"]):
                    if "image" in requirements:
                        rec["waitingReason"] = "image_model_capability_not_authorized"
                    continue
                if source["funding"] == "metered" or (source["funding"] == "subscription" and not allow_subscription):
                    continue
                pool = source["quotaPool"]
                pool_path = root / "resource-pools" / (pool + ".json")
                entered = False
                try:
                    width = admission.width if admission is not None else 1
                    if admission is not None and (not worker_id or admission.pool != pool or len(bindings) != 1):
                        raise ValueError("worker pool changed")
                    with pool_capacity.slot(pool_path, admission):
                        entered = True
                        if pool_capacity.cooling_until(pool_path) > now():
                            continue
                        # Opt-in only: an explicitly associated account must have
                        # fresh, sufficient observed quota before starting a prompt.
                        if source.get("quotaProvider"):
                            observed = qe.route_evidence(qe.read_json(root / "quota-live.json"),
                                                         source["quotaProvider"], binding["model"])
                            if observed["status"] != "quota_ok":
                                rec["waitingReason"] = observed["status"]
                                continue
                        external = bridge_level is not None or source["adapter"] == "ag-ui"
                        attempt = {"protocol": "ag-ui" if external else "acp", "sourceId": source["id"], "platform": source["platform"], "model": binding["model"], "quotaPool": pool}
                        rec.pop("waitingReason", None)
                        rec["attempts"].append(attempt)
                        atomic_json(receipt_path, rec)
                        def observe(ok):
                            if temporary is None and not worker_id and (bridge_level is None or prompt_started):
                                try:
                                    continuity.observe(sys.modules[__name__], root, seat, binding, source, ok, action=None if probe else action, invocation=invocation)
                                except OSError:
                                    continuity.warn_evidence_once("health write")
                        prompt_started = False
                        try:
                            session_context = (conversation_store.Conversation(
                                root, conversation_id, seat, action, author, source["id"], binding)
                                if conversation_id is not None else None)
                            with (session_context if session_context is not None else contextlib.nullcontext(None)) as conversation:
                                if external and (conversation is not None or images):
                                    raise PreflightError("ag_ui_text_only")
                                key = None if conversation is not None or external else reuse_key(
                                    root, source, binding, seat=seat, action=action, author=author,
                                    effort=effort, enabled=not worker_id and factory is open_client and source["adapter"] != "codex", temporary=temporary)
                                directory_root = continuity.workspace(root, seat) if conversation is None else None
                                def bridge_factory(current, cwd):
                                    if current["adapter"] == "codex":
                                        from dispatch_routes import codex_route
                                        if not codex_route():
                                            raise PreflightError("codex_gateway_unverified")
                                    return ag_ui.Client(current, binding["model"], bridge_level)
                                with connect(source, bridge_factory if bridge_level is not None else factory, key=key, directory_root=directory_root,
                                             working_directory=conversation.cwd if conversation is not None else None) as (client, cwd):
                                    if admission is not None and not external:
                                        worker_memory.attach(admission, client)
                                    if external:
                                        if action in ("review", "reject", "verify", "compliance") and not client.reports_model:
                                            raise PreflightError("model_identity_required")
                                        if bridge_level is None and (binding["minEffort"] != "default" or binding["maxEffort"] != "default"
                                                or effort not in ("min", "max", "default")):
                                            raise PreflightError("effort_outside_bounds")
                                        session, level = client, bridge_level or "default"
                                        attempt.update(protocol="ag-ui", runId=client.run, modelVerified=False)
                                        client.conn.connect()
                                    else:
                                        session = BoundSession(client, cwd).open(
                                            session_id=conversation.session_id if conversation is not None else None,
                                            require_resume=conversation is not None, require_image=bool(images))
                                        if conversation is not None:
                                            conversation.persist(session.sid)
                                        level = session.bind(binding, policy, effort)
                                    try:
                                        client.cancel_check = cancel_check
                                    except Exception:
                                        if cancel_check is not None:
                                            return record_cancellation("cancel_signal_unavailable")
                                    def guard(options):
                                        opt = effort_option(options)
                                        actual = opt.get("currentValue") if opt else None
                                        attempt["observedEffort"] = actual
                                        return (confirm(options, model_option, binding["model"])
                                                and actual == session.locked_effort
                                                and confirm(options, effort_option, actual))
                                    if not external:
                                        client.config_guard = guard
                                    client.bound_session_id = session.sid
                                    def blocker():
                                        try:
                                            if before_prompt is not None and before_prompt() is not True:
                                                return "authorization_changed"
                                            if width > 1 and pool_capacity.cooling_until(pool_path) > now():
                                                return "pool_cooling"
                                            if source.get("quotaProvider") and qe.route_evidence(
                                                    qe.read_json(root / "quota-live.json"), source["quotaProvider"],
                                                    binding["model"])["status"] != "quota_ok":
                                                return "quota_evidence_changed"
                                        except Exception:
                                            return "authorization_changed"
                                    wait, hold = blocker(), None
                                    if not wait:
                                        hold, wait = spend_account.reserve(root, binding, source, invocation, fingerprint, spend_scope)
                                    if hold:
                                        # Reservation may block.
                                        wait = blocker()
                                        if wait:
                                            spend_account.withdraw_unsent(root, invocation, fingerprint)
                                    if wait:
                                        cancelled, failed = cancellation_status()
                                        if cancelled:
                                            return record_cancellation("before_prompt", state_check_failed=failed)
                                        attempt.update(state="preflight_failed", reason=wait)
                                        rec["waitingReason"] = wait
                                        atomic_json(receipt_path, rec)
                                        if wait == "authorization_changed":
                                            return rec
                                        continue
                                    attempt.update(sessionId=session.sid, effort=level, requestedEffort=level, observedEffort=None if external else level, state="prompt_started")
                                    if dispatch_generation is not None:
                                        rec["dispatchGeneration"] = dispatch_generation
                                    expected = admission.revision if admission is not None else None
                                    if not spend_intent.publish(root, receipt_path, rec, hold, expected, atomic_json, scope=spend_scope):
                                        if hold:
                                            spend_account.withdraw_unsent(root, invocation, fingerprint)
                                        attempt.update(state="preflight_failed", reason="budget_changed")
                                        rec["waitingReason"] = "budget_changed"
                                        atomic_json(receipt_path, rec)
                                        return rec
                                    prompt_started = True
                                    prompt_blocks = [{"type": "text", "text": prompt}]
                                    prompt_blocks.extend(image.prompt_block() for image in images)
                                    spend_intent.require_current(root, receipt_path, rec, hold, spend_scope,
                                                                 binding, source, blocker)
                                    reply = _send(client, external, session, prompt, prompt_blocks, attempt)
                                    error = reply.get("error") if isinstance(reply, dict) else None
                                    delay = quota_delay(error)
                                    if delay is not None:
                                        pool_capacity.extend_cooldown(pool_path, now() + delay)
                                    cancelled, state_check_failed = cancellation_status()
                                    if getattr(client, "cancel_requested", False) or cancelled:
                                        phase = getattr(client, "cancel_phase", None) or "response_race"
                                        return record_cancellation(
                                            phase,
                                            protocol_cancel_sent=bool(getattr(client, "cancel_sent", False)),
                                            protocol_cancel_error=getattr(client, "cancel_error", None),
                                            state_check_failed=(state_check_failed or
                                                bool(getattr(client, "cancel_check_failed", False))))
                                    failure = getattr(client, "failure", None) if external else None
                                    if not isinstance(reply, dict) or failure or getattr(client, "_reader_error", None) or getattr(client, "config_violation", False):
                                        attempt["state"] = "uncertain"
                                        rec["state"] = "needs_review"
                                        rec["recoveryReason"] = failure or "transport_response_unverified"
                                        if isinstance(reply, dict) and not failure:
                                            rec["output"] = ""
                                        atomic_json(receipt_path, rec)
                                        observe(False)
                                        return rec
                                    attempt["state"] = "response_received"
                                    text = "".join(client.text_parts)
                                    result = reply.get("result") if isinstance(reply, dict) else None
                                    rec["state"] = "completed" if (not error and isinstance(result, dict) and result.get("stopReason") == "end_turn" and text.strip() and not client.permission_requests and not getattr(client, "config_violation", False)) else "needs_review"
                                    if probe and rec["state"] == "completed" and text.strip() != "READY":
                                        rec["state"] = "needs_review"
                                        rec["recoveryReason"] = "probe_response_mismatch"
                                    rec["output"] = text
                                    if isinstance(result, dict):
                                        attempt["stopReason"] = result.get("stopReason")
                                    atomic_json(receipt_path, rec)
                                    observe(rec["state"] == "completed")
                                    if key is not None and rec["state"] == "completed":
                                        client.mark_reusable()
                                    return rec
                        except conversation_store.StoreError as exc:
                            observe(False)
                            if prompt_started:
                                rec["state"] = "needs_review"
                                attempt["state"] = "uncertain"
                                atomic_json(receipt_path, rec)
                                return rec
                            attempt.update(state="preflight_failed", reason=exc.stage)
                            rec["waitingReason"] = exc.stage
                            atomic_json(receipt_path, rec)
                            if conversation_id is not None:
                                return rec
                        except PreflightError as exc:
                            observe(False)
                            if prompt_started:
                                rec["state"] = "needs_review"
                                attempt["state"] = "uncertain"
                                atomic_json(receipt_path, rec)
                                return rec
                            attempt.update(state="preflight_failed", reason=exc.stage)
                            rec["waitingReason"] = exc.stage
                            delay = quota_delay(exc.error)
                            if delay is not None:
                                pool_capacity.extend_cooldown(pool_path, now() + delay)
                            atomic_json(receipt_path, rec)
                        except Exception:
                            observe(False)
                            # Unknown transport failure after the crash fence must
                            # not become another potentially charged execution.
                            if prompt_started or rec["state"] in ("in_flight", "completed", "needs_review"):
                                rec["state"] = "needs_review"
                                attempt["state"] = "uncertain"
                                atomic_json(receipt_path, rec)
                                return rec
                            attempt.update(state="preflight_failed", reason="adapter_error")
                            if conversation_id is not None:
                                rec["waitingReason"] = "adapter_error"
                            atomic_json(receipt_path, rec)
                except BlockingIOError:
                    if entered:  # A failed receipt write after sending is not pool contention.
                        raise
        atomic_json(receipt_path, rec)
        return rec


def main():
    import resource_config as config_admin
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data-dir", default=os.environ.get("CONSOLE_DATA_DIR", str(ROOT / "data")))
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("discover")
    sub.add_parser("config-show")
    sub.add_parser("init-workspaces")
    checkout = sub.add_parser("checkout")
    checkout.add_argument("--seat", required=True, choices=org.SEATS)
    checkout.add_argument("--repo", required=True)
    checkout.add_argument("--base", required=True)
    sub.add_parser("status")
    for command in ("set-sources", "set-bindings", "set-agent-pool"):
        edit = sub.add_parser(command)
        edit.add_argument("--expected-revision", required=True)
        edit.add_argument("--input", required=True)
        if command == "set-bindings":
            edit.add_argument("--seat", required=True)
            edit.add_argument("--emergency-revoke", action="store_true")
    p = sub.add_parser("run-text")
    p.add_argument("--seat", required=True)
    p.add_argument("--action", required=True)
    p.add_argument("--author-seat")
    p.add_argument("--invocation", required=True)
    p.add_argument("--input", required=True, help="original text/checkpoint input file")
    p.add_argument("--effort", default="min", help="min, max, or exact native level within every selected model's bounds")
    p.add_argument("--allow-subscription", action="store_true")
    p.add_argument("--conversation-id", help="explicit local alias for provider-native ACP session/resume")
    p.add_argument("--source-id", help="required with --conversation-id; pins the conversation to one configured source")
    p.add_argument("--image", action="append", default=[], help="explicit local PNG/JPEG input; may be repeated up to four times")
    a = sub.add_parser("run-agent-text")
    a.add_argument("--seat", required=True, choices=("muse.1", "shangshu.1"))
    a.add_argument("--agent", required=True)
    a.add_argument("--task", required=True)
    a.add_argument("--invocation", required=True)
    a.add_argument("--input", required=True)
    a.add_argument("--effort", default="min")
    a.add_argument("--allow-subscription", action="store_true")
    args = ap.parse_args()
    root = Path(args.data_dir)
    runtime = sys.modules[__name__]
    if args.command in ("set-sources", "set-bindings", "set-agent-pool"):
        value = json.loads(Path(args.input).read_text())
        kw = ({"sources": value} if args.command == "set-sources" else
              {"agent_pool": value} if args.command == "set-agent-pool" else
              {"seat": args.seat, "bindings": value, "emergency_revoke": args.emergency_revoke})
        rev = config_admin.change(root, runtime, args.expected_revision, **kw)
        print(json.dumps({"revision": rev, "saved": True}))
        return 0
    if args.command == "checkout":
        root.mkdir(parents=True, exist_ok=True)
        tree = continuity.checkout(root, runtime, args.seat, args.repo, args.base)
        print(json.dumps({"workspace": str(tree), "base": args.base}))
        return 0
    if args.command == "init-workspaces":
        root.mkdir(parents=True, exist_ok=True)
        for seat in org.SEATS:
            continuity.workspace(root, seat)
        print(json.dumps({"workspaces": len(org.SEATS)}))
        return 0
    if args.command == "status":
        report = config_admin.status(root, runtime)
        atomic_json(root / "resource-status-live.json", report)
        print(json.dumps(report, ensure_ascii=False))
        return 0
    sources, registry, index, rev = config_admin.snapshot(root, runtime)
    if args.command == "config-show":
        print(json.dumps({"revision": rev, "sources": sources, "seats": [{"id": sid, "role": record["role"],
            "displayName": record["displayName"], "bindings": record["bindings"]} for sid, record in registry["seats"].items()], "agentPool": registry["agentPool"]}, ensure_ascii=False))
        return 0
    if args.command == "discover":
        report = discover(index)
        report["sourceRevision"] = config_admin.revision(sources, {})
        atomic_json(root / "model-resources-live.json", report)
        print(json.dumps(report, ensure_ascii=False))
        return 0
    if args.command == "run-agent-text":
        pool = registry["agentPool"]
        rec = run_bound(root, index, pool["bindings"], args.invocation, Path(args.input).read_text(),
                        seat=args.seat, action="delegate" if args.seat == "muse.1" else "dispatch",
                        effort=args.effort, allow_subscription=args.allow_subscription,
                        temporary={"agent": args.agent, "task": args.task}, capacity=pool["maxConcurrent"])
    else:
        seat = registry["seats"].get(args.seat)
        if not seat:
            raise ValueError("unknown seat")
        bindings = seat["bindings"]
        if args.conversation_id is not None:
            if not identifier(args.source_id):
                raise ValueError("--conversation-id requires a valid --source-id")
            bindings = [b for b in bindings if b["sourceId"] == args.source_id]
            if len(bindings) != 1:
                raise ValueError("--source-id must select exactly one binding for this seat")
        elif args.source_id is not None:
            raise ValueError("--source-id is only valid with --conversation-id")
        rec = run_bound(root, index, bindings, args.invocation, Path(args.input).read_text(),
                        seat=args.seat, action=args.action, author=args.author_seat, effort=args.effort,
                        allow_subscription=args.allow_subscription, conversation_id=args.conversation_id,
                        images=acp_images.load_images(args.image),
                        required=("text", "image") if args.image else ("text",))
    result = {"state": rec["state"], "invocation": args.invocation,
              "receipt": str(root / "resource-receipts" / (args.invocation + ".json"))}
    if rec.get("waitingReason"):
        result["waitingReason"] = rec["waitingReason"]
    print(json.dumps(result, ensure_ascii=False))
    return 0 if rec["state"] == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())

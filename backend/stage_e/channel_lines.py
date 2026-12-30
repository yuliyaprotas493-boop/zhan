"""Public summaries of selected old projections. Nothing here calls a provider.

Copy orca-live.json, sessions-live.json and acp-live.json without renaming.
approvals.json accepts a getApprovals response or one copied hook-inbox/done
(or pending) object. crewvela-results.json accepts one copied results/<id>.json.
For either kind, multiple individually selected objects may be wrapped in
{"records":[...]}. Never enumerate an inbox, queue journal, config or account.
"""
from collections import Counter, defaultdict
import re

from .channel_desk import _at, _require, _text
from .legacy_source import read_snapshot

_LINES = {"main":"主线", "research":"研究", "kernel":"内核", "stream":"流式界面",
          "console":"工程控制台", "infra":"工具与通道"}
_TASK = {"completed":"已完成", "succeeded":"已完成", "running":"处理中", "dispatched":"已派出",
         "pending":"待开始", "queued":"排队中", "failed":"失败", "cancelled":"已取消", "blocked":"卡住"}
_HOOKS = {"claude-code":"Claude", "codex":"Codex", "qoder":"Qoder", "qoder-cn":"Qoder CN",
          "zcode":"ZCode", "gemini":"Gemini", "opencode":"OpenCode", "minimax":"MiniMax"}
_NAMES = {**_HOOKS, "opencode-acp":"OpenCode ACP", "muse":"Muse", "agy":"Antigravity",
          "glm":"GLM", "claude":"Claude", "mcode":"MiniMax", "qoder-intl":"Qoder 国际",
          "minimax-mcode":"MiniMax", "opencode-free":"OpenCode 免费线路", "qwen-code":"Qwen Code"}
_STAGE = {"spawn":"启动", "initialize":"初始化", "session/new":"新建会话", "authenticate":"验证身份",
          "session/set_config_option":"选择模型", "session/prompt":"发送消息", "done":"接收回复"}
_SESSION = {"running":"处理中", "waiting":"等待中", "active":"有活动", "idle":"空闲",
            "unverified":"待核对", "error":"错误", "failed":"失败", "queued":"排队中"}
_KIND = {"permission":"权限申请", "question":"提问", "plan":"计划审批"}


def provider_name(value):
    return _NAMES.get(value.strip().lower(),"") if isinstance(value,str) else ""


def _stamp(value):
    ms = value if type(value) is int else _at(value)
    return ms if ms and 0 < ms < 8640000000000000 else None


def _list(raw, limit=10000):
    _require(type(raw) is list and len(raw) <= limit and all(type(r) is dict for r in raw))
    return raw


def _row(name, label, at=None, detail=""):
    return dict(name=name, label=label, at=at, detail=detail)


def _group(title, rows, at, note):
    return dict(title=title, rows=rows, at=at, note=note)


def _orca(doc, now):
    # refresh_orca selects smoke tasks first, not the busiest/latest worker.
    # If only tasks are available, reproduce that rule in their export order.
    six = list(_list(doc.get("sixLines", []), 64))
    derived = not six
    if derived:
        tasks = _list(doc.get("tasks"))
        for key in _LINES:
            lane = [t for t in tasks if t.get("line") == key]
            smoke = [t for t in lane if t.get("task_title") == f"sixline-{key}-smoke"]
            if lane:
                task = (smoke or lane)[-1]
                six.append(dict(line=key, status=task.get("status"), completedAt=task.get("completed_at")))
    rows, seen = [], set()
    for i, line in enumerate(six):
        key = line.get("line")
        _require(isinstance(key, str) and key and key not in seen)
        seen.add(key)
        name = _text(line.get("name"), 48)
        if not re.fullmatch(r"[一-龥A-Za-z0-9（）() ·_-]+", name):
            name = _LINES.get(key, f"线路 {i+1}")
        label = _TASK.get(line.get("status"), "状态待核对")
        done = _stamp(line.get("completedAt")) if label=="已完成" else None
        rows.append(_row(name, label, done))
    status = doc.get("serverRunning")
    server = "采集时检测到服务进程。" if status is True else (
        "采集时未检测到服务进程。" if status is False else "未记录服务进程状态。")
    how = "按旧任务推算，优先采用线路测试。" if derived else "原记录优先采用线路测试。"
    return _group("Orca 派活线路", rows, _stamp(doc.get("readAt")),
                  server+how+"完成时间仅指这次任务，无法证明线路当前可用。")


def _sessions(doc, now):
    _require(doc.get("schema")=="console-sessions-live/v1")
    sources = doc.get("sources", {})
    _require(isinstance(sources, dict))
    per_agent, events, pending = defaultdict(list), {}, defaultdict(set)
    for item in _list(doc.get("sessions")):
        agent = item.get("agent")
        if agent in _NAMES:
            per_agent[agent].append(item)
    for event in _list(doc.get("hookEventsRecent", [])):
        agent, stamp = event.get("agent"), _stamp(event.get("atMs"))
        if agent in _HOOKS and stamp and stamp<=now and event.get("event"):
            events[agent] = max(stamp,events.get(agent,0))
    for item in _list(doc.get("waitingForYou", [])):
        agent, key = item.get("agent"), item.get("id")
        if agent not in _NAMES or item.get("kind") not in _KIND or not isinstance(key,str) or not key:
            continue
        until = _stamp(item.get("expiresAtMs"))
        if until and until <= now:
            continue
        pending[agent].add(key)
        evidence = item.get("evidence")
        if evidence in ("live hook PermissionRequest","live gemini BeforeTool hook",
                         "live opencode plugin permission.asked","live opencode plugin permission.v2.asked",
                         "live opencode plugin form.created"):
            stamp = _stamp(item.get("createdAtMs"))
            if stamp and stamp<=now:
                events[agent] = max(events.get(agent,0),stamp)
    rows, absent = [], []
    for key,name in _NAMES.items():
        if key not in per_agent and key not in events and key not in pending:
            if key in _HOOKS and key!="minimax":
                absent.append(name)
            continue
        sessions = per_agent.get(key, [])
        by_state = Counter(_SESSION.get(r.get("state"),"待核对") for r in sessions)
        states = "、".join(f"{s} {n}" for s,n in by_state.items())
        label = states or ("未读到会话" if key in sources else "未提供会话")
        # collector.CAPABILITIES.installed is static explanatory text, not
        # installation telemetry. Only show the event actually seen.
        hook = "曾收到审批插件事件" if key in events else "插件安装待核对"
        if key in ("minimax","mcode","minimax-mcode"):
            hook = "无审批插件，权限请求走 ACP"
        elif key not in _HOOKS:
            hook = "未提供插件记录"
        if pending.get(key):
            hook += f"，快照中待答 {len(pending[key])} 条"
        stamp = events.get(key)
        if stamp:
            hook += "。上次插件事件"
        else:
            stamp = max((_stamp(r.get("lastActivityMs") or r.get("lastActivityAt")) or 0 for r in sessions),default=0) or None
            if stamp:
                hook += "。最近活动"
        rows.append(_row(name,label,stamp,hook))
    note = "会话状态由旧版按活动推断，出现事件不代表已获审批授权。"
    if absent:
        note += "未读到会话或插件事件的有"+"、".join(absent)+"。"
    if not any(r["name"]=="MiniMax" for r in rows):
        note += "MiniMax 无审批插件，权限请求走 ACP。"
    return _group("会话与审批事件",rows,_stamp(doc.get("generatedAt") or doc.get("generatedAtMs")),note)


def _approvals(doc, now):
    # Hook cards have answerable. Only an archived, settled authorization
    # result can say whether a particular old decision was authorized.
    if any(k in doc for k in ("cards","history","hookByAgent")):
        records = _list(doc.get("cards",[])) + _list(doc.get("history",[]))
        hooks = _list(doc.get("hookByAgent",[]),64)
    else:
        records, hooks = _list(doc.get("records",[doc])), []
    grouped, installed = defaultdict(list), {}
    for hook in hooks:
        key = hook.get("agent")
        if key in _HOOKS:
            _require(key not in installed)
            flag = hook.get("installed",hook.get("hookInstalled"))
            installed[key] = flag if type(flag) is bool else None
    for rec in records:
        _require(isinstance(rec.get("agent"),str) and isinstance(rec.get("id"),str) and rec["id"])
        if rec["agent"] in _NAMES and rec.get("kind") in _KIND:
            grouped[rec["agent"]].append(rec)
    rows, absent = [], []
    for key,name in _NAMES.items():
        if key not in installed and key not in grouped:
            if key in _HOOKS and key!="minimax":
                absent.append(name)
            continue
        flag = installed.get(key)
        hook = "快照标记已安装" if flag is True else ("快照标记未安装" if flag is False else "插件安装待核对")
        if key=="opencode-acp":
            hook = "ACP 权限请求"
        elif key in ("minimax","mcode","minimax-mcode"):
            hook = "无审批插件，权限请求走 ACP"
        auth, at = "未提供授权结果", None
        history = [r for r in grouped[key] if type(r.get("settledAtMs")) is int and _stamp(r["settledAtMs"])]
        settled = {r["id"] for r in history}
        pending = {r["id"]:r for r in grouped[key] if r["id"] not in settled}
        if history:
            at = max(r["settledAtMs"] for r in history)
            latest = [r for r in history if r["settledAtMs"]==at]
            if len(latest)==1 and at<=now:
                item = latest[0]
                value = item.get("authorized")
                if value is False or item.get("storageError") or item.get("storageReady",True) is not True:
                    auth = "该次审批未获授权"
                elif value is True:
                    auth = "该次审批人获授权"
                    applied = item.get("appliedOptionKind")
                    if applied in ("allow_once","allow_always"):
                        auth += "，原记录为允许"
                    elif applied=="reject_once":
                        auth += "，原记录为拒绝"
            else:
                auth = "授权记录待核对"
            if auth=="未提供授权结果":
                auth = "原申请已归档，未提供授权结果"
        if pending:
            expired = sum(0 < (_stamp(r.get("expiresAtMs")) or 0) <= now for r in pending.values())
            hook += f"，待答记录 {len(pending)-expired} 条"
            if expired:
                hook += f"，已过期 {expired} 条"
        rows.append(_row(name,hook,at,auth))
    note = "授权只指该家最后一条归档中的审批人。插件安装、可答复或留有姓名均不能证明授权。"
    if absent:
        note += "未提供插件或授权记录的有"+"、".join(absent)+"。"
    if not any(key in grouped or key in installed for key in ("minimax","mcode","minimax-mcode")):
        note += "MiniMax 无审批插件，权限请求走 ACP。"
    return _group("审批插件与授权",rows,_stamp(doc.get("generatedAt")),note)

_ACP_LOCAL_FIELDS = {
    "schema","mode","model","network","requests","calls","limit","maxOutput","firstChunkMs",
    "elapsedMs","inferenceMs","usage","error","requestDigest","replyDigest",
}
_CREW_LOCAL_FIELDS = (_ACP_LOCAL_FIELDS-{"firstChunkMs"})|{"version","resultDigest"}
_ACP_LOCAL_LABELS = {"check":"本机已建会话，未提问", "denied":"零额度，已拒绝提问", "prompt":"本机记录收到回复"}


def _local_bounds(data):
    _require(data["network"]=="loopback" and data["model"]=="Qwen3-4B-Q4_K_M"
             and data["mode"] in _ACP_LOCAL_LABELS
             and all(_number(data[key]) is not None for key in ("requests","calls","limit","maxOutput","elapsedMs"))
             and data["maxOutput"]==64 and 0<data["elapsedMs"]<=1200000)
    mode = data["mode"]
    _require(data["limit"]==int(mode=="prompt") and data["calls"]<=data["limit"]
             and data["calls"]<=data["requests"]<=1)
    return mode


def _local_metrics(data,mode):
    asked, answered = mode!="check", mode=="prompt"
    _require(data["error"]==("budget_denied" if mode=="denied" else None)
             and data["requests"]==int(asked) and data["calls"]==int(answered))
    for key,available in (("requestDigest",asked),("replyDigest",answered)):
        digest = data[key]
        _require(isinstance(digest,str) and re.fullmatch("[0-9a-f]{64}",digest) if available else digest is None)
    elapsed,usage = data["inferenceMs"],data["usage"]
    if answered:
        _require(_number(elapsed) is not None and 0<elapsed<=data["elapsedMs"] and type(usage) is dict
                 and set(usage)=={"prompt","completion","total"} and all(_number(v) is not None for v in usage.values())
                 and 0<usage["prompt"]<=4096-64 and 0<usage["completion"]<=64
                 and usage["prompt"]+usage["completion"]==usage["total"])
    else:
        _require(elapsed is None and usage is None)


def _local_acp(probe):
    """Accept only the public, metered export. A private receipt is never a snapshot."""
    data = probe["local"]
    qwen=probe["provider"]=="qwen-code"
    agent=({"name":"qwen-code","title":"Qwen Code","version":"0.34.0"} if qwen else
           {"name":"OpenCode","version":"1.19.6"})
    name=_NAMES.get(probe["provider"])
    _require((qwen or probe["provider"]=="opencode") and type(data) is dict and set(data)==_ACP_LOCAL_FIELDS
             and data["schema"]=="zhan-acp-local/v1")
    mode = _local_bounds(data)
    if probe.get("ok") is False and data["error"]!="budget_denied":
        # No free-form provider errors and no partial response digests on failure.
        stage = probe.get("stage")
        _require(stage in _STAGE and stage!="done" and isinstance(data["error"],str) and data["error"])
        return _row(name,"本机"+_STAGE[stage]+"失败",detail="请在隔离目录中核对原回执。")
    _require(probe.get("agent")==agent
             and _number(probe.get("protocolVersion"))==1 and _number(probe.get("permissionRequests"))==0
             and probe.get("ok") is (mode!="denied")
             and probe.get("stage")=={"check":"done-no-prompt","denied":"session/prompt","prompt":"done"}[mode]
             and probe["stopReason"]==("end_turn" if mode=="prompt" else None))
    _local_metrics(data,mode)
    first = data["firstChunkMs"]
    _require((_number(first) is not None and data["inferenceMs"]<=first<=data["elapsedMs"])
             if mode=="prompt" else first is None)
    row = _row(name,_ACP_LOCAL_LABELS[mode],detail=agent["version"]+" · ACP v1 · 仅本机回环 · 权限请求 0 次")
    row["local"] = {key:data[key] for key in sorted(_ACP_LOCAL_FIELDS)}
    return row


def _acp(doc, now):
    rows, seen = [], set()
    stamp = _stamp(doc.get("generatedAt"))
    has_local = False
    for probe in _list(doc.get("providers"),64):
        key, stage = probe.get("provider"), probe.get("stage")
        _require(isinstance(key,str) and key and key not in seen and isinstance(stage,str))
        seen.add(key)
        if "local" in probe:
            has_local = True
            try:
                _require(stamp and stamp<=now)
                rows.append(_local_acp(probe))
            except (TypeError,KeyError,ValueError):
                # Never fall back to a successful legacy label on an inconsistent local result.
                rows.append(_row(_NAMES.get(key,"其他线路"),"本机回执待核对",
                                 detail="请核对原报告中的模型、调用次数、用量和摘要。"))
            continue
        label = "结果待核对"
        if probe.get("ok") is False:
            label = _STAGE.get(stage,"探测")+"失败"
        elif probe.get("ok") is True:
            if stage=="done-no-prompt":
                label = "已建会话，未发消息"
            elif stage=="done":
                label = "旧版记录收到回复"
        count = probe.get("permissionRequests")
        note = f"上次探测遇到权限请求 {count} 次" if type(count) is int and 0<count<2**31 else ""
        rows.append(_row(_NAMES.get(key,f"其他线路 {len(rows)+1}"),label,detail=note))
    note = ("本机回执只反映当次隔离运行，未核实签名或当前可用性。" if has_local else "")
    if not has_local or len(rows)>1:
        note += "报告可能合并多次探测，生成时间不代表每家的测试时间。探测不授予工具权限。"
    return _group("ACP 会话探测",rows,stamp,note)


def _local_crew(item,at,count):
    data = item["local"]
    _require(set(item)=={"id","member","ts","ok","dispatchStarted","exit","local"}
             and item["member"]=="opencode-free" and re.fullmatch("[0-9a-f]{64}",item["id"])
             and type(data) is dict and set(data)==_CREW_LOCAL_FIELDS and data["schema"]=="zhan-crewvela-local/v1"
             and data["version"]=="1.19.6" and re.fullmatch("[0-9a-f]{64}",data["resultDigest"]))
    mode = _local_bounds(data)
    _require(mode in ("prompt","denied") and item["dispatchStarted"] is True and data["elapsedMs"]<=300000
             and item["ok"] is (mode=="prompt") and _number(item["exit"])==int(mode=="denied"))
    _local_metrics(data,mode)
    row = _row("OpenCode 本机",_ACP_LOCAL_LABELS[mode],at,f"选中 {count} 条 · 1.19.6 命令行 · 仅本机回环")
    row["local"] = {key:data[key] for key in sorted(_CREW_LOCAL_FIELDS)}
    return row


def _crew(doc, now):
    members, seen = defaultdict(list), set()
    for item in _list(doc.get("records",[doc])):
        uid, key = item.get("id"), item.get("member")
        _require(isinstance(uid,str) and uid and uid not in seen and isinstance(key,str) and key)
        seen.add(uid)
        # The native adapter key is historical. Never attribute an offline generation
        # to a free plan, including when someone selects a private result by mistake.
        local = "local" in item or item.get("model")=="zhan/Qwen3-4B-Q4_K_M"
        members[key,local].append(item)
    rows = []
    for (key,local),records in members.items():
        times = [_stamp(r.get("ts")) or 0 for r in records]
        at = max(times) or None
        selected = at and at<=now and min(times)>0 and times.count(at)==1
        if local:
            try:
                _require(selected)
                rows.append(_local_crew(records[times.index(at)],at,len(records)))
            except (TypeError,KeyError,ValueError):
                rows.append(_row("本机命令行","本机回执待核对",detail="请核对导出文件、调用次数、用量和摘要。"))
            continue
        label = "结果待核对"
        if selected:
            item = records[times.index(at)]
            if item.get("dispatchStarted") is False:
                label = "未发出"
            elif item.get("ok") is False:
                label = "会话失败"
            elif (item.get("ok") is True and item.get("dispatchStarted") is True and
                  type(item.get("exit")) is int and item["exit"]==0):
                label = "旧版记录收到回复"
        rows.append(_row(_NAMES.get(key,f"其他线路 {len(rows)+1}"),label,at,f"选中 {len(records)} 条"))
    note = "只显示所选副本中每条线路的最近结果和发起时间。"
    if any(local for _,local in members):
        note += "本机回执只反映当次隔离运行，未核实签名或线上额度。"
    return _group("CrewVela 会话结果",rows,None,note)


_PROJECTIONS = (
    ("orca-live.json", "Orca 派活", _orca, 1800, "refresh_orca"),
    ("sessions-live.json", "会话与审批事件", _sessions, 120, "collector"),
    ("approvals.json", "审批插件与授权", _approvals, None, None),
    ("crewvela-results.json", "CrewVela 会话", _crew, None, None),
    ("acp-live.json", "ACP 探测", _acp, None, None),
)


def _notice(doc, stamp, at, ttl, writer):
    if doc.get("refreshFailed") or doc.get("ok") is False or doc.get("error"):
        return "上游报告读取失败，以下仅供复核。"
    if "_envelope" in doc:
        meta = doc["_envelope"]
        _require(isinstance(meta,dict))
        updated = _stamp(meta.get("updated_at"))
        valid = meta.get("ttl_sec")
        if (not writer or meta.get("schema")!="console-envelope/v1" or meta.get("writer_id")!=writer
                or meta.get("source_ok") is not True or meta.get("mode")!="live" or
                type(meta.get("seq")) is not int or meta["seq"]<=0 or not updated or type(valid) is not int
                or not 0<valid<=(120 if writer=="collector" else 300) or updated>at):
            return "上游生成记录待核对。"
        if updated+valid*1000<at:
            return "记录已过期。"
    if doc.get("stale") or (ttl and stamp and at-stamp>ttl*1000):
        return "记录已过期。"
    if stamp and stamp>at:
        return "记录时间晚于本机时间。"
    return "未提供采集时间。" if ttl and not stamp else ""


# The legacy collector can carry a raw provider error in this field. Only exact,
# documented categories are safe to turn into guidance.
_API_HINTS = {
    "api-error:authentication_failed":"上次请求认证失败，请在原平台检查登录状态，随后重新采集",
    "api-error:usage-limit":"上次请求触及用量上限，请在原平台核对可用额度与重置时间",
    "api-error:model-unsupported":"上次请求的模型不受支持，请核对该渠道可用的模型",
}


_UNKNOWN = {
    "api-error":"上次请求失败，未取得用量", "empty-session":"空会话，尚未产生用量",
    "window-unknown-ratio-only":"仅有原始占比，窗口未知", "window-unknown":"窗口未知",
    "no-assistant-yet":"尚无回复", "no-usage":"没有用量记录", "no-usage-rows":"没有用量记录",
    "no-model-usage-rows":"没有模型用量记录", "no-assistant-tokens":"回复没有词元读数",
    "usage-zero-no-ratio":"用量字段为零，未提供占比", "token-count-info-null":"用量信息为空",
    "no-token-count":"没有词元计数", "compacted-awaiting-next-turn":"压缩后等待下一轮读数",
    "transcript-missing":"找不到会话记录", "rollout-missing":"找不到会话记录",
    "db-missing":"找不到会话库", "db-read-failed":"会话库读取失败",
    "unsupported-agent":"尚未接入此平台的用量采集", "unsupported":"尚未接入此平台的用量采集",
    "api-shell-no-session":"没有持久会话或上次派活的用量记录",
    "no-seat-session":"未找到归属这个席位的会话", "host-not-exposed":"宿主没有提供用量",
}


def _number(value):
    return value if type(value) is int and 0 <= value < 2**53 else None


def _water(row, index, seat, at):
    agent = row.get("agent")
    provider = provider_name(agent)
    name = _text(row.get("name" if seat else "seatName"),24)
    if not re.fullmatch(r"[一-龥·]{1,20}",name) or name in (row.get("seatId"),row.get("sessionId"),row.get("id")):
        name = ""
    label = (name or f"席位 {index}") if seat else f"会话 {index}"+(" · "+name if name else "")
    if provider:
        label += " · "+provider

    # Only the category is public. Suffixes, source strings, titles, paths,
    # error messages and identifiers can contain private transcript data.
    reason = row.get("unknownReason")
    code = reason.split(":",1)[0] if type(reason) is str else ""
    tokens = _number(row.get("contextTokens"))
    window = _number(row.get("windowTokens"))
    pct = row.get("usedPct")
    if type(pct) not in (int,float) or not 0<=pct<=100:
        pct = None
    source = row.get("source" if seat else "contextSource")
    estimated = row.get("contextEstimated",False) is not False or (
        isinstance(source,str) and ("估算" in source or "反推" in source))
    ratio = (code=="window-unknown-ratio-only" or
             (not code and source=="provider真占比context_usage_ratio×实证窗口反推(估算)"))
    window_hint = row.get("windowSource")
    derived_window = isinstance(window_hint,str) and ("反推" in window_hint or "估算" in window_hint)
    if code:
        tokens = None
        if not ratio:
            pct = None
    bounds = row.get("fallbackEstimate")
    lower = row.get("fallbackLowerBound",row.get("tokensLowerBound"))
    if lower is None and type(bounds) is dict:
        lower = bounds.get("tokensLowerBound")
    lower = _number(lower)
    if tokens is None and lower and not ratio:
        # A character-count floor never proves the percentage of a window.
        pct = None
    if pct is None:
        usage = "占比未知"
    elif (estimated or derived_window) and not ratio:
        usage = f"估算占比 {pct}%"
    elif ratio:
        usage = f"原始占比 {pct}%"
    else:
        usage = f"占比 {pct}%"
    parts = []
    if agent in ("api-shell","antigravity"):
        parts.append("上次派活记录")
    if tokens is not None:
        prefix = "反推约 " if ratio else "估算约 " if estimated else "占用 "
        parts.append(f"{prefix}{tokens:,} 个词元")
    else:
        detail = _API_HINTS.get(reason) if type(reason) is str else None
        parts.append(detail or _UNKNOWN.get(code,"未提供占用读数"))
    if window:
        parts.append(("窗口反推约 " if derived_window else "窗口 ")+f"{window:,} 个词元")
    elif code not in ("window-unknown-ratio-only","window-unknown"):
        parts.append("窗口未知")
    if lower and tokens is None:
        parts.append(f"可见下限约 {lower:,} 个词元，不作占比")
    stamp = _stamp(row.get("lastActivityAt"))
    if not stamp:
        parts.append("上次活动时间未知")
    elif stamp>at:
        parts.append("活动时间晚于本机时间")
    return _row(label,usage,stamp,"。".join(parts)+"。")


def _context(doc, at):
    sessions = _list(doc.get("sessions",[]))
    seats = _list(doc.get("seats",[]))
    note = "只列旧版上次采集的上下文，不把累计用量计入占比。"
    if "sessions" not in doc:
        note += "未提供会话明细。"
    if "seats" not in doc:
        note += "未提供席位读数，不按平台推断归属。"
    total, skipped = _number(doc.get("sessionsTotal")),_number(doc.get("sessionsTruncated"))
    if skipped or total and total>len(sessions):
        note += "只包含部分会话。"
    group = _group("旧版上下文用量",[_water(row,i,False,at) for i,row in enumerate(sessions,1)],
                   _stamp(doc.get("generatedAt")),note)
    group["seats"] = [_water(row,i,True,at) for i,row in enumerate(seats,1)]
    group["source"] = "context-live.json"
    group["notice"] = _notice(doc,group["at"],at,600,"context_guard")
    return group


def project(root, at, notices, *, context=None):
    """Independently reduce each source. Never forward paths, requests or replies."""
    groups = []
    if context is not None and ("sessions" in context or "seats" in context):
        try:
            groups.append(_context(context,at))
        except (TypeError, ValueError, RecursionError):
            notices.append("旧版上下文用量暂时无法核对。")
    for file,title,reduce,ttl,writer in _PROJECTIONS:
        try:
            data = read_snapshot(root,file,limit=16*1024*1024 if writer else 4*1024*1024)
            if data is not None:
                group = reduce(data,at)
                group["source"] = file
                group["notice"] = "" if reduce is _crew else _notice(data,group["at"],at,ttl,writer)
                groups.append(group)
        except (TypeError, ValueError, OSError, RecursionError):
            notices.append(title+"记录暂时无法核对。")
    return groups

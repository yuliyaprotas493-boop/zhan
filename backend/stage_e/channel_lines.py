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
          "minimax-mcode":"MiniMax", "opencode-free":"OpenCode 免费线路"}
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

def _acp(doc, now):
    rows, seen = [], set()
    for probe in _list(doc.get("providers"),64):
        key, stage = probe.get("provider"), probe.get("stage")
        _require(isinstance(key,str) and key and key not in seen and isinstance(stage,str))
        seen.add(key)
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
    return _group("ACP 会话探测",rows,_stamp(doc.get("generatedAt")),
                  "报告可能合并多次探测，生成时间不代表每家的测试时间。探测不授予工具权限。")


def _crew(doc, now):
    members, seen = defaultdict(list), set()
    for item in _list(doc.get("records",[doc])):
        uid, key = item.get("id"), item.get("member")
        _require(isinstance(uid,str) and uid and uid not in seen and isinstance(key,str) and key)
        seen.add(uid)
        members[key].append(item)
    rows = []
    for key,records in members.items():
        times = [_stamp(r.get("ts")) or 0 for r in records]
        at = max(times) or None
        label = "结果待核对"
        if at and at<=now and min(times)>0 and times.count(at)==1:
            item = records[times.index(at)]
            if item.get("dispatchStarted") is False:
                label = "未发出"
            elif item.get("ok") is False:
                label = "会话失败"
            elif (item.get("ok") is True and item.get("dispatchStarted") is True and
                  type(item.get("exit")) is int and item["exit"]==0):
                label = "旧版记录收到回复"
        rows.append(_row(_NAMES.get(key,f"其他线路 {len(rows)+1}"),label,at,f"选中 {len(records)} 条"))
    return _group("CrewVela 会话结果",rows,None,"只显示所选副本中每家的最近结果和发起时间。")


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


def project(root, at, notices):
    """Independently reduce each source. Never forward paths, requests or replies."""
    groups = []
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

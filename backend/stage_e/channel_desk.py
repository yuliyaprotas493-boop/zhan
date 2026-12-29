"""Read owner-selected v1 snapshots. Local choices never operate on the source."""
from datetime import datetime
import re
import sqlite3

from batch2_protocol import Refusal, digest
from verification.review_sources import digest as snapshot_digest
from .dialogue_store import Conflict, check, now
from .legacy_source import LegacyInvalid, Selection, read_snapshot, source_directory

# Match channel_tasks_base. Replies are informational and do not count as decisions.
_KINDS = ("approval", "question", "failed", "takeover", "compression", "reply")
_STATES = ("running", "queued", "paused", "failed", "waiting", "completed", "cancelled", "blocked")
_ACTIONS = {
    "approval": ["approve", "reject", "delegate"],
    "question": ["answer", "delegate"],
    "failed": ["resume", "reassign", "cancel", "delegate"],
    "takeover": ["reassign", "delegate"],
    "compression": ["compress", "skip", "delegate"],
    "reply": ["read"],
}
# Only display fields are projected. Never copy contracts, old drafts, credentials,
# command output, session IDs or paths into either the response or the journal.
_PRIVATE = re.compile(
    r"bearer|token|api[\W_]*key|password|passwd|secret|cookie|credential|private[\W_]*key|"
    r"authorization|密钥|令牌|密码|凭据|[a-z0-9_=-]{32,}|sk-[a-z0-9_-]{9,}|"
    r"[/\\][a-z_.~][^ ]*[/\\]|(?:^|\s)[/~\\]|[a-z]:\\|://|cwd=|rc=\d|"
    r"traceback|\x60{3}|[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ud800-\udfff]", re.I)


def _text(value, limit=300):
    if not isinstance(value, str) or len(value) > limit or _PRIVATE.search(value):
        return ""
    line = " ".join(value.split())
    return line if line.isprintable() else ""


def _person(name):
    label = _text(name, 60)
    return label if re.search("[一-龥]", label) else ""


def _at(value):
    try:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) and len(value) < 48 else None
        if parsed and parsed.tzinfo:
            return int(parsed.timestamp() * 1000)
    except (ValueError, OSError, OverflowError):
        pass
    return None


def _require(ok):
    if not ok:
        raise LegacyInvalid("invalid channel snapshot")


def _rows(rows, *, mapping=False):
    _require(isinstance(rows, dict if mapping else list) and len(rows) <= 10000)
    result = {}
    for key, row in (rows.items() if mapping else enumerate(rows)):
        _require(isinstance(row, dict))
        uid = row.get("id")
        _require(isinstance(uid, str) and 0 < len(uid) <= 256 and uid.strip()
                 and uid not in result and (not mapping or key == uid))
        result[uid] = row
    return result


def _issue(scope, family, row, kind, task=None, channel=None):
    task, channel = task or {}, channel or {}
    title = _text(row.get("title"))
    if kind == "failed" and title.startswith("Task failed:"):
        title = _text(task.get("instruction"), 1500)
    detail = _text(row.get("body"), 1500)
    raw = row.get("items", [])
    _require(isinstance(raw, list) and len(raw) <= 128)
    parts = [_text(item) for item in raw]
    incomplete = not title or not all(parts) or (bool(row.get("body")) and not detail)
    actions = list(_ACTIONS[kind])
    targets = []
    if "reassign" in actions:
        members = channel.get("members", [])
        _require(isinstance(members, list) and len(members) <= 256)
        names = [_person(m) for m in members if m != task.get("owner")]
        targets = list(dict.fromkeys(n for n in names if n))
        if not targets:
            actions.remove("reassign")
    if kind == "approval" and (incomplete or len(set(parts)) != len(parts)):
        actions.remove("approve")
        incomplete = True
    # A new revision or new request cannot inherit an earlier answer. The export
    # clock, channel display name and other tasks are intentionally not inputs.
    version = [row.get(f) for f in ("id", "created_at", "revision", "task_id", "channel_id",
                                    "title", "body", "items", "sessionId")]
    if kind == "compression":
        # The old guard reuses an id per agent/session, even after the terms
        # change. Bind the decision to those terms, including fractional cost.
        version.append(snapshot_digest([row.get(f) for f in (
            "agent", "contextTokens", "windowTokens", "usedPct", "estAfterTokens", "estCostUsd", "note")]))
    uid = digest([scope, family, kind, version, task.get("created_at")])
    return dict(id=uid, kind=kind, title=title or "原文待核对", detail=detail,
                parts=[p or "此项内容未显示" for p in parts], incomplete=incomplete,
                actions=actions, targets=targets, at=_at(row.get("created_at")),
                task=digest([scope, "task", task["id"]]) if task else None)


def _channels(root, scope, *, attention_only=False):
    data = read_snapshot(root, "channel-tasks.json", limit=16 * 1024 * 1024)
    ledger = data is not None
    if ledger:
        _require(type(data.get("schema_version")) is int and data["schema_version"] == 1)
    else:
        data = read_snapshot(root, "console-attention.json", limit=16 * 1024 * 1024)
        if data is None:
            return None, []
        _require(data.get("schema") == "console-attention/v1")
    channels, tasks, inbox = (_rows(data.get(name), mapping=ledger) for name in ("channels", "tasks", "attention"))
    issues, rows, failures = [], [], set()
    for item in inbox.values():
        tid, kind = item.get("task_id"), item.get("type")
        _require(tid is None or isinstance(tid, str))
        if kind == "failed":
            failures.add(tid)
        if item.get("state") in ("resolved", "dismissed", "cancelled"):
            continue
        _require(item.get("state") == "open" and kind in _KINDS and kind != "compression")
        task = tasks.get(tid, {})
        channel = channels.get(task.get("channel_id") or item.get("channel_id"))
        issues.append(_issue(scope, "attention", item, kind, task, channel))

    for tid, task in tasks.items():
        parent = task.get("parent")
        _require(parent is None or isinstance(parent, str))
        if attention_only and (task.get("state") not in ("failed","blocked") or tid in failures):
            continue
        channel = channels.get(task.get("channel_id"), {})
        state = task.get("state")
        title = _text(task.get("instruction"), 1500)
        reason = _text(task.get("error"), 500)
        rows.append(dict(id=digest([scope, "task", tid]), title=title or "任务标题待核对",
                         parent=digest([scope, "task", parent]) if parent else None,
                         state=state if state in _STATES else "unknown", detail=reason,
                         channel=_text(channel.get("name"), 80), owner=_person(task.get("owner")),
                         at=_at(task.get("updated_at"))))
        # A failed branch can arrive without an attention row. Never duplicate a
        # reported failure or turn ordinary waiting for children into a failure.
        if state in ("failed", "blocked") and tid not in failures:
            item = dict(id=tid, revision=task.get("revision"), created_at=task.get("updated_at"),
                        title=title, body=reason, task_id=tid, channel_id=task.get("channel_id"))
            issues.append(_issue(scope, "task-issue", item, "failed", task, channel))
    return rows, issues


def _queue(root, scope):
    from .channel_lines import provider_name
    data = read_snapshot(root, "queue.json")
    if data is None:
        return None
    entries = _rows(data.get("entries"))
    rows = []
    for uid, entry in entries.items():
        state = entry.get("status")
        # QueueBoard's delivered-and-awaiting-reply rule. A queued entry is
        # never counted twice as running, even if a source total says otherwise.
        awaiting = state == "delivered" and entry.get("roomStatus") in ("pending", "delivered")
        if awaiting:
            state = "running"
        if state not in ("running", "queued", "paused", "failed", "dead", "sending", "delivered", "cancelled"):
            state = "unknown"
        sender, owner = entry.get("from"),entry.get("to")
        tries, maximum = entry.get("attempts"),entry.get("maxAttempts")
        reason = "已送到，仍在等回复。" if awaiting else ""
        if state in ("failed","dead","paused") and entry.get("error"):
            message = entry["error"][:500].lower() if isinstance(entry["error"],str) else ""
            reason = next((text for hints,text in (
                (("待我定","审批"),"原平台等待审批。"),
                (("timeout","超时"),"投递超时，请核对原平台回执。"),
                (("未连接","断开"),"原平台未连接。"),
                (("拒绝","权限","permission"),"原平台拒绝操作，请核对权限。"),
            ) if any(word in message for word in hints)), "原平台报告异常，详情请回原处核对。")
        rows.append(dict(id=digest([scope, "queue", uid]), state=state,
                         title=_text(entry.get("text"), 1500) or "消息内容待核对",
                         sender=provider_name(sender) or _person(sender), owner=provider_name(owner) or _person(owner),
                         detail=reason, attempts=tries if type(tries) is int and 0<=tries<2**31 else None,
                         maxAttempts=maximum if type(maximum) is int and 0<maximum<2**31 else None,
                         deliveredAt=_at(entry.get("deliveredAt")) if state in ("running","delivered") else None,
                         nextAttemptAt=_at(entry.get("nextAttemptAt")) if state=="queued" else None,
                         at=_at(entry.get("updatedAt") or entry.get("createdAt"))))
    return rows


def _compression(data, scope):
    if data is None or "approvals" not in data:
        return None
    result = []
    for row in _rows(data.get("approvals")).values():
        if row.get("decision") or row.get("status") in ("approved", "skipped"):
            continue
        _require(row.get("status") == "pending")
        pending = _issue(scope, "compression", row, "compression")
        current, estimate = row.get("contextTokens"), row.get("estAfterTokens")
        if type(current) is int and 0 < current < 2**53:
            pending["detail"] = f"原申请列出的占用为 {current:,} 个词元。"
            if type(estimate) is int and 0 < estimate < 2**53:
                pending["detail"] += f"压缩后预计保留 {estimate:,} 个词元。"
            cost = row.get("estCostUsd")
            if type(cost) in (int,float) and 0 <= cost < 2**53:
                pending["detail"] += f"预计费用 {cost} 美元。"
            note = _text(row.get("note"),500)
            if note:
                pending["detail"] += " "+note
        else:
            pending["detail"] = "未取得当前词元数，请先核对原申请。"
            pending["actions"].remove("compress")
            pending["incomplete"] = True
        result.append(pending)
    return result


def _project(root, scope, *, attention_only=False):
    notices = []
    try:
        tasks, issues = _channels(root, scope, attention_only=attention_only)
    except (TypeError, ValueError, RecursionError):
        tasks, issues = None, []
        notices.append("频道任务与待办暂时无法核对。")
    try:
        queue = None if attention_only else _queue(root, scope)
    except (TypeError, ValueError, RecursionError):
        queue = None
        notices.append("消息队列暂时无法核对。")
    # Use the very same owner-checked bytes for usage and compression.
    try:
        context = read_snapshot(root, "context-live.json")
        if context is not None:
            _require(context.get("schema","context-live/v1")=="context-live/v1" and
                     any(k in context for k in ("sessions","seats","approvals")))
    except (TypeError, ValueError, RecursionError):
        context = None
        notices.append("旧版上下文用量及压缩申请暂时无法核对。")
    try:
        requests = _compression(context, scope)
    except (TypeError, ValueError, RecursionError):
        requests = None
        notices.append("压缩申请暂时无法核对。")
    issues.extend(requests or [])
    issues.sort(key=lambda i: (_KINDS.index(i["kind"]), i["at"] is None, i["at"] or 0))
    lines = []
    if not attention_only:
        from .channel_lines import project
        lines = project(root, now(), notices, context=context)
    return dict(connected=bool(lines) or any(v is not None for v in (tasks, queue, requests)), lines=lines,
                tasks=None if attention_only else tasks, queue=queue, attention=issues, notices=notices, history=[])


def _record(db, scope, issues, body):
    check(isinstance(body, dict) and {"id", "choice"} <= set(body) <= {"id", "choice", "note"}
          and isinstance(body["id"], str) and isinstance(body["choice"], str)
          and isinstance(body.get("note", ""), str), "请核对所选事项。")
    uid, choice, note = body["id"], body["choice"], body.get("note", "").strip()
    issue = next((item for item in issues if item["id"] == uid), None)
    check(issue is not None, "来源或事项已更改，请刷新后核对。")
    check(choice in issue["actions"], "这项处置不可用。")
    check(not note or _text(note, 500) == " ".join(note.split()), "请使用五百字以内的普通文字，不要填写凭据或路径。")
    if choice == "reassign":
        check(note in issue["targets"], "请从同一频道选择其他接手人。")
    if choice == "answer":
        check(note, "请先写下答复。")
    db.execute("""CREATE TABLE IF NOT EXISTS channel_desk_choices(
        scope TEXT NOT NULL, id TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
        choice TEXT NOT NULL, note TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY(scope,id))""")
    prior = db.execute("SELECT choice,note FROM channel_desk_choices WHERE scope=? AND id=?",
                       (scope, uid)).fetchone()
    if prior:
        check(prior == (choice, note), "本机已记录其他决定，请刷新核对。")
        return False
    db.execute("INSERT INTO channel_desk_choices VALUES(?,?,?,?,?,?,?)",
               (scope, uid, issue["kind"], issue["title"], choice, note, now()))
    return True


def _history(db, scope, view):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='channel_desk_choices'").fetchone():
        return
    # Scope + immutable item version binds choices to one source. An old choice
    # need not be in the visible history page to keep the same item settled.
    decided = set()
    rows = db.execute("""SELECT id,kind,title,choice,note,at FROM channel_desk_choices
                        WHERE scope=? ORDER BY at DESC,rowid DESC""", (scope,))
    for uid, kind, title, choice, note, at in rows:
        decided.add(uid)
        if len(view["history"]) < 200:
            view["history"].append(dict(id=uid, kind=kind, title=title, choice=choice, note=note, at=at))
    view["historyCount"] = len(decided)
    view["attention"] = [i for i in view["attention"] if i["id"] not in decided]


def _authorize(host):
    book = getattr(host, "deliberations", None)
    if getattr(host, "personal_space", None) is not True or not book or book.authorize() is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    return book


def _scope(root, book):
    # Events already include their own source, version and original terms in
    # _issue. Updating an unrelated quota snapshot must not revive them.
    if type(root) is Selection:
        return digest(["channel-desk/selected/v1", book.binding])
    info = source_directory(root).stat()
    return digest(["channel-desk/v1", book.binding, info.st_dev, info.st_ino])


def count_pending(db, root, book):
    """Caller owns personal authorization and the read transaction. Never count replies."""
    if root is None:
        return 0, False
    try:
        scope = _scope(root,book)
        view = _project(root,scope,attention_only=True)
        _history(db,scope,view)
        if _scope(root,book)!=scope:
            return 0, True
        return sum(i["kind"]!="reply" for i in view["attention"]), bool(view["notices"])
    except (ValueError, OSError, sqlite3.Error):
        return 0, True


def dispatch(host, suffix, body=None):
    if not ((suffix == "" and body is None) or (suffix == "decide" and body is not None)):
        return 404, {"error": "找不到这项操作。"}, "json"
    try:
        book = _authorize(host)
        changed = False
        root = getattr(host.workbench, "legacy_source", None)
        if root is None:
            check(body is None, "未接入旧版记录。")
            view = dict(connected=False, tasks=None, queue=None, attention=[], history=[], notices=[], lines=[])
        else:
            scope = _scope(root, book)
            # A write transaction serializes conflicting choices across windows.
            # Re-read the actual source after taking the lock, never trust UI facts.
            with book._db(write=body is not None) as db:
                view = _project(root, scope)
                if body is not None:
                    changed = _record(db, scope, view["attention"], body)
                _history(db, scope, view)
                check(getattr(host.workbench, "legacy_source", None) == root and _scope(root, book) == scope,
                      "当前来源已更改，请重新读取。")
        _authorize(host)
        if changed:
            hub = getattr(host.workbench, "dialogue_hub", None)
            if hub is not None:
                hub.dialogue_changed()
        return 200, dict(version=1, actionAllowed=False, liveDispatch=False, **view), "json"
    except Refusal:
        return 403, {"error": "请从已授权的个人空间查看。"}, "json"
    except Conflict as exc:
        return 409, {"error": str(exc)}, "json"
    except (sqlite3.Error, ValueError, OSError):
        return 503, {"error": "本机记录无法核对，请刷新后确认。"}, "json"

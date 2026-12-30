"""Read-only sampling, optionally continued by this personal service until stopped."""
from collections import Counter, deque
import logging
import os
import re
from secrets import token_hex
from threading import Event, Lock, Thread

from batch2_protocol import Refusal
from orca.freshness_core import evaluate
from .channel_desk import _at as _instant, _rows, _text
from .dialogue_store import Conflict, check, now
from .legacy_source import LegacyInvalid, Selection, read_snapshot, source_directory


# The age limit concerns the document, not a person or a request in its history.
# Ledger and getQueue have no collection clock. Never substitute a file mtime.
_FILES = {
    "ledger": ("频道任务账本", "channel-tasks.json", None, None, None),
    "export": ("频道任务导出", "console-attention.json", "generated_at", 120, None),
    "queue": ("消息队列", "queue.json", "generatedAt", 120, None),
    "sessions": ("会话明细", "sessions-live.json", "generatedAt", 120, "collector"),
    "context": ("会话用量", "context-live.json", "generatedAt", 600, "context_guard"),
    "quota": ("额度", "quota-live.json", "fetched_at", 900, "refresh"),
    "cost": ("费用", "cost-live.json", "generatedAt", 900, "cost_refresh"),
    "search": ("实时搜查", "realtime-search-live.json", "generatedAt", 300, "realtime_search"),
    "loop": ("快照循环", "snapshot-loop-live.json", "lastOkAt", 120, "snapshot_loop"),
    "watchdog": ("线路巡检报告", "watchdog-status.json", "at", 300, None),
    "probe": ("数据时效与一致性报告", "freshness-live.json", "at", 300, "freshness_probe"),
}
_CHECKS = {
    "sessions":"会话", "feed":"动态", "mirror":"会话副本", "snapshot":"总览快照", "published":"已发布快照",
    "snapshotLoop":"快照循环", "snapshotLoopStale":"快照循环报告过期", "quota":"额度", "dashboard":"仪表盘",
    "seatBindings":"席位绑定", "context":"会话用量", "botQuota":"席位额度", "sessionsFormat":"会话格式",
    "runningConsistency":"会话和动态人数", "snapshotConsistency":"快照人数", "mirrorConsistency":"副本同步",
    "singleWriter":"采集器数量", "workers":"在岗登记", "workersVsSessions":"在岗和会话人数",
    "writerUnverified":"采集进程数量与身份未核对", "runningUnknown":"部分运行人数未提供",
    "zeroRunningWithActivity":"有活动但无在岗登记", "unregisteredActivity":"未登记的活动",
    "spaceDb":"空间存储", "spaceDb.realtime":"空间实时记录", "spaceDb.dashboard":"空间仪表盘", "spaceDb.sansheng":"空间分工",
}
# Only these checks use freshness_probe.py's maxAgeSec. Other checks
# (writer count, membership, etc.) cannot be aged as if they were clocks.
_PROBE_MAX = {"sessions","feed","mirror","snapshot","published","snapshotLoop","dashboard","quota","seatBindings"}
_PROBE_FIXED = {"context":600, "botQuota":600, "spaceDb":180, "spaceDb.realtime":900, "spaceDb.sansheng":900}
_LINES = ("collector","quota","orca","infra","cost","context","queue","backup","sse","freshness")
_SSE_REASONS = {"healthz-down":"健康检查未通过", "seq-stuck":"推送序号停滞",
                "scan-stuck":"扫描停滞", "heartbeat-stopped":"心跳停止"}
_LEVELS = ("ok", "warn", "alarm")
_INIT = Lock()
_INTERVAL = 30


def _require(condition):
    if not condition:
        raise LegacyInvalid()


def _count(value):
    return value if type(value) is int and 0 <= value < 2**53 else None


def _at(value):
    # Zero is also used for unset clocks. Keep a single invalid timestamp
    # from breaking the viewer's validation of all independent sources.
    stamp = _instant(value)
    return stamp if stamp is not None and stamp > 0 else None


def _list(value, limit=1000):
    _require(type(value) is list and len(value) <= limit and all(type(v) is dict for v in value))
    return value


def _safe_name(value):
    name = _text(value, 80)
    if re.search(r"私密|私人|账号|帐号|搜索词|查询词|private|account|query|\d{7,}", name, re.I):
        return ""
    return name if re.fullmatch(r"[一-龥A-Za-z0-9（）() ·_-]+", name) else ""


def _cause(value):
    # Classify only a known error prefix. Numbers or keywords embedded in
    # a URL, a query, a path or an arbitrary message are not diagnoses.
    if not isinstance(value, str) or not value.strip():
        return None
    prefix = value.lstrip()[:128]
    http = re.match(r"HTTP\s*(?:Error\s*:?\s*)?([45][0-9]{2})(?=[:\s]|$)", prefix, re.I)
    if http:
        code = http[1]
        if code.startswith("5"):
            return "server"
        return {"401":"access", "403":"access", "404":"missing", "410":"missing",
                "408":"timeout", "429":"rate"}.get(code, "request")
    if re.match(r"(?:<urlopen error )?(?:TimeoutError|timed out|(?:read |connect(?:ion)? )?timeout)\b", prefix, re.I):
        return "timeout"
    return "other"


def _diff_counts(value):
    # collector/realtime_search.py keeps at most 4,000 characters. Count
    # only +/- lines inside identifiable unified diff hunks, never filenames.
    if not isinstance(value, str) or len(value) > 4000:
        return None
    added = removed = 0
    remaining = None
    for line in value.splitlines():
        header = re.match(r"^@@ -[0-9]+(?:,([0-9]{1,9}))? \+[0-9]+(?:,([0-9]{1,9}))? @@", line)
        if header:
            remaining = [int(n or "1") for n in header.groups()]
        elif remaining is not None:
            if line.startswith("+"):
                added += 1
                remaining[1] -= 1
            elif line.startswith("-"):
                removed += 1
                remaining[0] -= 1
            elif line.startswith(" "):
                remaining[0] -= 1
                remaining[1] -= 1
            elif not line.startswith("\\ "):
                return None
            if min(remaining) < 0:
                return None
            if not any(remaining):
                remaining = None
    return dict(added=added, removed=removed) if added or removed else None


def _search(data):
    _require(data.get("schema") == "console-realtime-search/v1")
    sources, names = [], set()
    detail = data.get("redacted", False) is False
    for i, src in enumerate(_list(data.get("sources"))):
        name = _safe_name(src.get("name"))
        if name:
            names.add(name)
        status = src.get("status")
        interval = _count(src.get("interval"))
        fails = _count(src.get("fails"))
        if status not in ("ok", "nochange", "never", "error") or type(src.get("stale", False)) is not bool:
            status = "unknown"
        if fails:
            status = "error"
        kind = src.get("type")
        sources.append(dict(type=kind if kind in ("page","feed") else "unknown",
                            cause=_cause(src.get("lastError")) if detail and status=="error" else None,
                            nextCheckAt=_at(src.get("nextCheckAt")),
                            name=name or f"搜查源 {i+1}", status=status, at=_at(src.get("lastCheckedAt")),
                            ttl=max(interval*3, 1800) if interval and interval < 2**31 else 3600,
                            stale=src.get("stale") is True, items=_count(src.get("items")), fails=fails))
    events = _list(data.get("events"), 10000)
    changes = []
    for event in reversed(events[-100:]):
        name, kind = _safe_name(event.get("source")), event.get("kind")
        changes.append(dict(name=name if name in names else "", at=_at(event.get("at")),
                            diffCounts=_diff_counts(event.get("diff")) if detail and kind=="page_changed" else None,
                            kind=kind if kind in ("new_entry", "page_changed", "hub_push") else "unknown"))
    return dict(sources=sources, events=changes, pending=_count(data.get("pending")),
                truncated=len(events)>len(changes) or data.get("eventsTruncated") is True)


def _watchdog(data):
    raw = data.get("lines")
    _require(data.get("schema") == "console-watchdog/v1" and type(raw) is dict)
    lines = []
    for key in _LINES:
        if key not in raw:
            continue
        line = raw[key]
        _require(type(line) is dict)
        ok, state = line.get("ok"), line.get("state")
        status = "unknown"
        notes = []
        if ok is False:
            status = state if state in ("BACKOFF","HEALING","FATAL") else "failed"
        elif ok is True and state == "RUNNING":
            status = "ok"
        if key in ("collector","sse"):
            if line.get("processAlive") is False:
                notes.append("未检测到进程")
            reasons = line.get("fakeReasons")
            if key == "sse" and type(reasons) is list and len(reasons)<=32:
                notes.extend(text for code,text in _SSE_REASONS.items() if code in reasons)
            if key == "sse":
                for field,code in (("healthzOk","healthz-down"),("heartbeatOk","heartbeat-stopped")):
                    if line.get(field) is False and _SSE_REASONS[code] not in notes:
                        notes.append(_SSE_REASONS[code])
                # A running process and an open socket do not prove delivery.
                if "heartbeatOk" in line and type(line["heartbeatOk"]) is not bool:
                    notes.append("未确认推送心跳")
                if "healthzOk" in line and type(line["healthzOk"]) is not bool:
                    notes.append("未确认健康检查")
            if line.get("fakeAlive") is True and not notes:
                notes.append("检测到进程无响应")
        elif key == "queue":
            if line.get("sourceReadable") is False:
                notes.append("无法读取队列")
            for field,title in (("backlog","积压"),("resourceWaiting","等待资源"),("outboxDead","待人工核对")):
                if amount := _count(line.get(field)):
                    notes.append(f"{title} {amount} 条")
        elif key == "freshness" and line.get("level") in ("warn","alarm"):
            notes.append("存在新鲜度提醒" if line["level"]=="warn" else "存在新鲜度告警")
        heartbeat, reported = _at(line.get("heartbeatAt")), _at(data.get("at"))
        if heartbeat and reported and heartbeat//1000 > reported//1000:
            notes.append("心跳晚于巡检报告")
        if status == "ok" and notes:
            status = "review"
        lines.append(dict(key=key,status=status,fails=_count(line.get("fails")),
                          heartbeatAt=heartbeat,
                          nextRetryAt=_at(line.get("nextRetryAt")) if status=="BACKOFF" else None,
                          note="，".join(notes)))
    return sorted(lines,key=lambda item:item["status"]=="ok")


def _probe(data):
    _require(data.get("schema") == "freshness-probe/v1" and data.get("level") in _LEVELS)
    checks = []
    maximum = _count(data.get("maxAgeSec")) or None
    for i, item in enumerate(_list(data.get("checks"), 256)):
        level, age = item.get("level"), item.get("ageSec")
        _require(level in _LEVELS and isinstance(item.get("name"), str))
        title = _CHECKS.get(item["name"], f"其他检查 {i+1}")
        seconds = age if type(age) in (int, float) and abs(age)<2**50 else None
        limit = maximum if item["name"] in _PROBE_MAX else _PROBE_FIXED.get(item["name"])
        checks.append(dict(name=title, level=level, age=seconds, limit=limit))
    worst = max([data["level"]] + [c["level"] for c in checks], key=_LEVELS.index)
    if not checks and worst == "ok":
        worst = "warn"
    return checks, worst


def _probe_counts(data):
    # Do not scrape numbers out of detail: it contains names, paths and PIDs.
    # Never add a worker list to a session count, even if the clocks match.
    rows = data["checks"]
    samples = {}
    invalid = False
    def one(name):
        nonlocal invalid
        items = [r for r in rows if r["name"]==name]
        if len(items)>1:
            invalid = True
        return items[0] if len(items)==1 else {}

    def size(item, field, dest, kind=str):
        nonlocal invalid
        if field not in item:
            return
        entries = item[field]
        if type(entries) is list and len(entries)<=10000 and all(type(v) is kind for v in entries):
            samples[dest] = len(entries)
        else:
            invalid = True

    size(data,"writers","writers",dict)
    workers = one("workers")
    size(workers,"expired","expired")
    size(workers,"running","workersRunning")
    size(one("unregisteredActivity"),"unmatched","unmatched")
    activity = one("zeroRunningWithActivity")
    if "active" in activity:
        count = _count(activity["active"])
        if count is not None:
            samples["active"] = count
        else:
            invalid = True
    pair = one("workersVsSessions")
    if pair:
        for key in ("sessionsRunning","workersRunningAsof","workersRunning"):
            n = _count(pair.get(key))
            if n is None or key in samples and samples[key]!=n:
                invalid = True
                samples.pop(key,None)
            else:
                samples[key] = n
        # Without a session timestamp the old checker substitutes the current
        # workers count. A warning on this clock also permits file mtime.
        session = one("sessions")
        age = session.get("ageSec")
        if (type(age) not in (int,float) or not 0<=age<2**50 or session["level"]=="warn"
                or one("sessionsFormat").get("level")!="ok"):
            samples.pop("workersRunningAsof",None)
        elif "workersRunningAsof" in samples and "sessionsRunning" in samples:
            equal = samples["sessionsRunning"]==samples["workersRunningAsof"]
            if equal != (pair["level"]=="ok"):
                invalid = True
                samples.pop("workersRunningAsof")
    return samples,invalid


def _queue_counts(data):
    # getQueue may be filtered or capped, and its legacy running counter
    # repeats queued. Use the same row-level rule as channel_desk._queue.
    counts = dict.fromkeys(("running","queued","sending","delivered","paused","failed","dead","cancelled","unknown"),0)
    for entry in _rows(data.get("entries")).values():
        status = entry.get("status")
        if status=="delivered" and entry.get("roomStatus") in ("pending","delivered"):
            status = "running"
        counts[status if type(status) is str and status in counts else "unknown"] += 1
    return counts


def _session_counts(data):
    _require(data.get("schema")=="console-sessions-live/v1")
    entries = _list(data.get("sessions"),10000)
    counts = dict.fromkeys(("running","waiting","queued","active","unverified","idle","failed","unknown"),0)
    for item in entries:
        state = item.get("state")
        if state=="error":
            state = "failed"
        counts[state if type(state) is str and state in counts else "unknown"] += 1
    declared = data.get("counts",{})
    expected = {k:counts[k] for k in ("running","waiting","active","unverified","idle")}
    expected["sessions"] = len(entries)
    warning = ""
    if type(declared) is not dict or any(k in declared and _count(declared[k])!=n for k,n in expected.items()):
        warning = "原汇总和会话明细未能核对，按明细列出。"
    elif declared.get("truncated"):
        warning = "原采集仅列出部分会话。"
    elif counts["unknown"]:
        warning = "部分会话状态不明。"
    return counts,warning


def _document(key, data):
    """Reduce once per changed file. Never cache the input document itself."""
    _, _, clock, _, writer = _FILES[key]
    stamp = _at(data.get(clock))
    note, failure, warning = "", "", ""
    search, checks, lines, counts = None, [], [], {}
    if key in ("ledger", "export"):
        mapping = key == "ledger"
        _require((type(data.get("schema_version")) is int and data["schema_version"] == 1)
                 if mapping else data.get("schema") == "console-attention/v1")
        _rows(data.get("channels"), mapping=mapping)
        _rows(data.get("attention"), mapping=mapping)
        tasks = _rows(data.get("tasks"), mapping=mapping)
        note = f"记录了 {len(tasks)} 项任务。"
    elif key == "queue":
        counts = _queue_counts(data)
        note = f"记录了 {sum(counts.values())} 条消息。"
        if counts["unknown"]:
            warning = "部分消息状态不明。"
    elif key == "sessions":
        counts, warning = _session_counts(data)
        note = f"记录了 {sum(counts.values())} 条会话。"
    elif key == "context":
        _require(data.get("schema", "context-live/v1") == "context-live/v1")
        _require(isinstance(data.get("sessions"), list) or isinstance(data.get("approvals"), list))
    elif key == "quota":
        providers = _list(data.get("providers", []))
        errors = sum(row.get("ok") is not True for row in providers)
        if errors:
            warning = f"有 {errors} 个渠道未取得额度。"
        elif not providers:
            warning = "没有渠道读数。"
    elif key == "cost":
        if not any(k in data for k in ("ledgerRows","activity","amountAccount","byPerson","byPersonCostUsd",
                                       "tokenAccount","costEstimate","snapshotTotalsForReconciliation")):
            warning = "没有可核对的费用项目。"
    elif key == "search":
        search = _search(data)
        daemon = data.get("daemon")
        if isinstance(daemon,dict) and daemon.get("running") is False:
            warning = "上次采集时未检测到搜查进程。"
        elif not search["sources"]:
            warning = "快照里没有搜查源。"
    elif key == "loop":
        _require(data.get("schema") == "snapshot-loop/v1")
        failures = _count(data.get("consecutiveFailures"))
        if failures or data.get("lastError"):
            failure = f"已连续失败 {failures} 次。" if failures else "上游报告循环失败。"
        cycles = _count(data.get("cycles"))
        if cycles is not None:
            note = f"旧版累计核对 {cycles} 轮。"
    elif key == "watchdog":
        lines = _watchdog(data)
        issues = sum(line["status"]!="ok" for line in lines)
        note = f"巡检时共 {len(lines)} 条线路，{issues} 条需核对。" if lines else "未提供可识别的线路。"
        if len(lines) < len(_LINES):
            warning = "巡检记录不完整。"
        elif issues:
            warning = "请查看下方线路明细。"
        elif data.get("ok") is not True:
            warning = "总结果未通过，请核对原报告。"
    elif key == "probe":
        checks, worst = _probe(data)
        counts, ambiguous = _probe_counts(data)
        issues = sum(item["level"]!="ok" for item in checks)
        note = f"巡检时共 {len(checks)} 项，{issues} 项需核对。" if checks else "未提供具体检查项。"
        if data.get("scope") == "local-five/v1":
            running = data.get("running")
            _require(type(running) is dict and running.keys() == {"sessions","feed","snapshot"} and
                     all(n is None or _count(n) is not None for n in running.values()) and
                     not counts and "writers" not in data and
                     any(c["name"] == "writerUnverified" and c["level"] == "warn" for c in data["checks"]))
            labels = ("会话", "动态", "总览")
            numbers = [running[k] for k in ("sessions", "feed", "snapshot")]
            note += "在跑人数　" + " · ".join(f"{label} {n if n is not None else '未知'}"
                                       for label, n in zip(labels, numbers)) + "。"
        if worst == "alarm":
            failure = "原报告有异常。"
        elif worst == "warn":
            warning = "请查看下方检查明细。" if issues else "请核对原报告。"
        if ambiguous:
            warning += "部分运行数缺失或相互矛盾，请核对原报告。"
    # Watchdog ok refers to the inspected lines, not the report's production.
    if data.get("refreshFailed") or (key!="watchdog" and data.get("ok") is False):
        failure = "上游报告采集失败。"
    if type(data.get("stale", False)) is not bool or type(data.get("ok", True)) is not bool:
        warning = "无法核对上游的状态标记。"
    envelope_until = None
    if "_envelope" in data:
        meta = data["_envelope"]
        _require(isinstance(meta,dict))
        updated, ttl = _at(meta.get("updated_at")), _count(meta.get("ttl_sec"))
        if meta.get("source_ok") is not True:
            failure = "上游未确认本轮数据有效。"
        elif (not writer or meta.get("schema") != "console-envelope/v1" or meta.get("writer_id") != writer
              or meta.get("mode") != "live" or not _count(meta.get("seq")) or not updated or not ttl
              or ttl > (900 if key in ("quota","cost") else 300)):
            failure = "无法核对数据的生成记录。"
        else:
            envelope_until = (updated, updated + ttl*1000)
    return dict(at=stamp, note=note, failure=failure, warning=warning, stale=bool(data.get("stale")),
                valid=envelope_until, search=search, checks=checks, lines=lines, cycle=_at(data.get("lastCycleAt")),
                counts=counts)


def _search_now(doc, at):
    if not doc:
        return None
    sources = []
    for src in doc["sources"]:
        stamp, status = src["at"], src["status"]
        reason = ""
        if status not in ("error", "never"):
            if stamp is None:
                status = "unknown"
            elif stamp > at:
                status = "future"
            elif src["stale"] or at-stamp > src["ttl"]*1000:
                status = "stale"
                reason = "上游标记为过期。" if src["stale"] else f"已超过 {src['ttl']} 秒的搜查时限。"
        elif status == "error" and stamp:
            if stamp > at:
                reason = "查验时间晚于本机时间，请核对时钟。"
            elif src["stale"] or at-stamp > src["ttl"]*1000:
                reason = "该来源的失败记录已过期。"
        sources.append(dict(name=src["name"], status=status, at=stamp, items=src["items"],
                            type=src["type"], cause=src["cause"], nextCheckAt=src["nextCheckAt"],
                            fails=src["fails"], reason=reason))
    return dict(doc, sources=sources)


def _aged_checks(doc, at):
    # Derive on every sample. The cached report remains exactly as observed.
    stamp = doc.get("at")
    elapsed = (at-stamp)/1000 if stamp and stamp<=at else None
    result = []
    for item in doc.get("checks",[]):
        age = item["age"]
        estimate = max(age,round(age+elapsed,3)) if elapsed is not None and age is not None and age>=0 else None
        # Preserve the v1 whole-second display even when the probe used tenths.
        shown = None if age is None else min(-1,round(age)) if age<0 else round(age)
        result.append(dict(item,age=shown,estimated=estimate))
    return result


def _row(key, doc, at, seen):
    title, _, _, limit, _ = _FILES[key]
    stamp = doc.get("at")
    state, reason = "current", ""
    valid = doc.get("valid")
    cycle = doc.get("cycle") if key == "loop" else None
    search = _search_now(doc.get("search"), at)
    if doc.get("missing"):
        state = "interrupted" if seen else "missing"
        reason = "上次有记录，本轮已读不到。" if seen else "所选目录未提供这份记录。"
    elif doc.get("invalid"):
        state, reason = "invalid", "请核对文件内容、大小和本人读取权限。"
    elif doc["failure"]:
        state, reason = "failed", doc["failure"]
    elif (stamp and stamp>at) or (valid and valid[0]>at) or (cycle and cycle>at):
        state, reason = "future", "记录时间晚于本机时间，请核对时钟。"
    elif doc["stale"]:
        state, reason = "stale", "上游标记为过期。"
    elif valid and valid[1]<at:
        state, reason = "stale", f"已超过生成记录注明的 {(valid[1]-valid[0])//1000} 秒有效期。"
    elif stamp is None:
        state, reason = "unknown", "没有可核对的采集时间。"
    elif limit and at-stamp > limit*1000:
        state, reason = "stale", f"已超过 {limit} 秒的更新时限。"
    elif doc["warning"]:
        state, reason = "warning", doc["warning"]
    elif search and any(src["status"] not in ("ok","nochange") for src in search["sources"]):
        state, reason = "warning", "部分搜查源的状态需要核对。"
    if state == "stale" and doc.get("warning"):
        reason += doc["warning"]
    if state in ("stale", "interrupted", "failed", "invalid", "future"):
        reason = _FILES[key][1] + "　" + reason
    active = dict(key=key, name=title, state=state, at=stamp, reason=reason, note=doc.get("note",""),
                  cycle=cycle)
    if doc.get("counts"):
        active["counts"] = doc["counts"]
    return active, search


def _fingerprint(root, name):
    if type(root) is Selection:
        return root.fingerprint(name)
    # Metadata is a cache invalidator only. Content timestamps above establish age.
    try:
        info = os.stat(root/name, follow_symlinks=False)
    except FileNotFoundError:
        return None
    return (info.st_dev, info.st_ino, info.st_size, info.st_ctime_ns, info.st_mode, info.st_nlink)


def _read(root, key, previous):
    filename = _FILES[key][1]
    try:
        mark = _fingerprint(root, filename)
        if mark is None:
            return None, {"missing": True}
        if previous and mark == previous[0]:
            return previous
        limit = (16 if key in ("ledger","export") else 4) * 1024 * 1024
        data = read_snapshot(root, filename, limit=limit)
        if data is None:
            return None, {"missing": True}
        _require(mark == _fingerprint(root, filename))
        return mark, _document(key, data)
    except (ValueError, TypeError, OSError, RecursionError):
        # Do not keep returning old values when a source can no longer be verified.
        return None, {"invalid": True}


class _Watch:
    def __init__(self):
        self.lock = Lock()
        self.worker = None
        self.halt = Event()
        self.ticket = None
        self.transition_count = 0
        self._reset()

    def _reset(self, scope=None):
        self.scope = scope
        self.ticket = token_hex(16) if scope else None
        self.cycles = self.failures = 0
        self.last_at = self.last_ok = self.recovered = None
        self.latest = None
        self.cache = {}
        self.seen = set()
        self.previous = {}
        self.search_samples = {}
        self.history = deque(maxlen=80)

    def cancel(self):
        # Dialogue.check can fail inside sample, including on the worker itself.
        # Never acquire a lock or wait for the worker here.
        self.halt.set()
        self.ticket = None

    def close(self):
        self.cancel()
        worker = self.worker
        if worker and worker.ident is not None:
            worker.join()

    def _active(self):
        return bool(self.worker and self.worker.is_alive() and not self.halt.is_set())

    def _monitor(self):
        return dict(scope=self.ticket, active=self._active(), intervalSec=_INTERVAL,
                    cycles=self.cycles, failures=self.failures, lastAt=self.last_at,
                    lastOkAt=self.last_ok, recoveredAt=self.recovered)

    def _beat(self, view):
        # Local readability is independent of the upstream clock and its health.
        self.cycles += 1
        self.last_at = view["readAt"]
        if view["error"] or not view["watching"] or any(row["state"] in ("invalid","interrupted") for row in view["rows"]):
            self.failures += 1
        else:
            if self.failures:
                self.recovered = self.last_at
            self.failures = 0
            self.last_ok = self.last_at

    def _run(self, service, root, pin):
        try:
            while not self.halt.wait(_INTERVAL):
                with self.lock:
                    if self.halt.is_set():
                        return
                    service.check()
                    before = self.previous.copy()
                    failed = bool(self.failures)
                    view = self.sample(service, root, background=True)
                    if self.halt.is_set():
                        return
                    self._beat(view)
                    changed = before != self.previous or failed != bool(self.failures)
                if changed:
                    service.changed()
        except Exception as exc:
            # Invalid documents are per-source states and retry next round.
            # A failed grant or changed directory must end this run instead.
            self.cancel()
            logging.warning("Local source watch stopped (%s)", type(exc).__name__)
        finally:
            if pin is not None:
                os.close(pin)

    def _start(self, service, root, view):
        check(view["watching"] and not view["error"], "未找到可核对的本机记录。")
        check(not self.worker or not self.worker.is_alive(), "正在停止本机保鲜，请稍后重新开启。")
        # Serialize publication and launch with Dialogue.close setting stopping.
        with service.lock:
            service.check()
            pin = None
            try:
                if type(root) is not Selection:
                    # Keep the original inode allocated while offline. Never
                    # use this descriptor to read past a missing path or grant.
                    pin = os.open(root,os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                    info = os.fstat(pin)
                    check(self.scope == (root,info.st_dev,info.st_ino), "快照目录发生变化，请重新核对。")
                self.halt = Event()
                self.worker = Thread(target=self._run,args=(service,root,pin),name="v9-source-watch",daemon=True)
                self.worker.start()
                pin = None  # Worker owns it until shutdown.
            except OSError:
                raise Conflict("快照目录不可用，请重新核对。") from None
            finally:
                if pin is not None:
                    os.close(pin)
            self._beat(view)

    def _transition(self, key, name, current, at, reason=""):
        prior = self.previous.get(key)
        if prior is not None and prior != current and prior != "missing":
            self.transition_count += 1
            self.history.appendleft(dict(name=name, before=prior, after=current, at=at, reason=reason))
        self.previous[key] = current

    def audit_history(self, root):
        """Read the mounted session's transitions without sampling or starting a watch."""
        with self.lock:
            if self.scope is None:
                return []
            check(root == self.scope[0])
            if type(root) is not Selection:
                info = source_directory(root).stat()
                check(self.scope == (root,info.st_dev,info.st_ino))
            # Each append advances the head once, even after the bounded deque
            # fills. The same change keeps its sequence on subsequent pages.
            return [(self.transition_count-i,r["at"],r["name"],r["before"],r["after"])
                    for i,r in enumerate(self.history)]

    def _compare_search(self, row, search):
        # A repeated view or export of the same check is not another check.
        # Keep two reduced observations, never the event text or a URL key.
        previous, self.search_samples = self.search_samples, {}
        if not search or row["state"] not in ("current", "warning"):
            return
        names = Counter(s["name"] for s in search["sources"])
        for source in search["sources"]:
            name, stamp = source["name"], source["at"]
            if (names[name] != 1 or re.fullmatch(r"(?:搜查源|监控源) *[0-9]+", name)
                    or source["status"] not in ("ok", "nochange", "error")
                    or source["reason"] or not stamp or stamp//1000 > row["at"]//1000):
                continue
            key = name, source["type"]
            now_check = {k:source[k] for k in ("at","status","items","fails")}
            old, prior, generated = previous.get(key, (None, None, None))
            before = None
            if old and row["at"] >= generated:
                if stamp > old["at"]:
                    before = old
                elif old == now_check:
                    before = prior
            if before:
                source["previous"] = before.copy()
            self.search_samples[key] = now_check, before, row["at"]

    def _unavailable(self, service, root, error, observe):
        service.check()
        watching = bool(self.seen and self.scope and self.scope[0] == root)
        missing = isinstance(error,FileNotFoundError) or isinstance(error.__cause__,FileNotFoundError)
        # A missing path can return. An untrusted directory, change of owner,
        # or revoked grant must end the watch instead of retrying it.
        retry = watching and missing and self._active()
        if not retry:
            self.cancel()
        at = now()
        self.cache = {}
        self.search_samples = {}
        if watching and not observe:
            self._transition("root","快照目录","interrupted",at)
        self.latest = dict(readAt=at,watching=watching,rows=[],checks=[],lines=[],search=None,history=[],
                           error="暂时找不到原快照目录。" if retry else
                           "无法核对快照目录，请检查目录是否仍存在且仅限本人读取。")
        return self.latest

    def sample(self, service, root, *, background=False, expected=None, observe=False):
        if (getattr(service.host,"personal_space",False) is not True or
                getattr(service.host.workbench,"legacy_source",None) != root):
            self.cancel()
            raise Refusal("DISCUSSION_GRANT_REVOKED")
        if self.scope and self.scope[0] != root:
            self.cancel()
            self._reset()
        if expected is not None:
            check(expected == self.ticket, "快照目录已变化，请重新核对。")
        if observe:
            check(self._active() and self.latest is not None, "本机保鲜已停止，请重新核对。")
        try:
            info = None if type(root) is Selection else source_directory(root).stat()
        except (LegacyInvalid, OSError) as exc:
            return self._unavailable(service,root,exc,observe)
        scope = (root, root.stamp) if info is None else (root, info.st_dev, info.st_ino)
        if scope != self.scope:
            self.cancel()
            check(not background and expected is None, "快照目录发生变化，请重新核对。")
            self._reset(scope)
        if observe:
            # Automatic UI updates consult the completed pass. Opening another
            # tab cannot pass off a foreground rescan as background recovery.
            return self.latest
        cache = {}
        for key in _FILES:
            if background and self.halt.is_set():
                raise Refusal("DISCUSSION_GRANT_REVOKED")
            cache[key] = _read(root, key, self.cache.get(key))
        at = now()
        service.check()
        try:
            same = (getattr(service.host,"personal_space",False) is True and
                    getattr(service.host.workbench,"legacy_source",None)==root and
                    (info is None or os.path.samestat(info, source_directory(root).stat())))
        except (LegacyInvalid, OSError) as exc:
            return self._unavailable(service,root,exc,observe)
        if not same:
            self.cancel()
            check(False, "快照目录发生变化，请重新核对。")
        if not background and not self.ticket:
            self.ticket = token_hex(16)
        self.cache = cache
        self._transition("root","快照目录","current",at)
        rows, search = [], None
        checks = _aged_checks(cache["probe"][1],at)
        for key, (_, doc) in cache.items():
            row, details = _row(key, doc, at, key in self.seen)
            if key=="probe":
                over = sum(c["estimated"] is not None and c["limit"] is not None and
                           c["estimated"]>c["limit"] for c in checks)
                if over:
                    row["note"] += f"按原记录推算，{over} 项已超限。"
                    if row["state"]=="current":
                        row["state"] = "warning"
            rows.append(row)
            if key=="search":
                search = details
                self._compare_search(row, search)
            if row["state"] != "missing":
                self.seen.add(key)
            self._transition(key,row["name"],row["state"],at,row["reason"])
        self.latest = dict(readAt=at, watching=bool(self.seen), rows=rows, search=search,
                           checks=checks, lines=cache["watchdog"][1].get("lines",[]),
                           history=list(self.history), error="")
        return self.latest


def handle(service, body):
    watch = getattr(service, "source_watch", None)
    if getattr(service.host,"personal_space",False) is not True:
        if watch:
            watch.cancel()
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    if type(body) is dict and set(body) == {"op", "samples"} and body["op"] == "probe":
        book = service.check()
        try:
            report = evaluate(body["samples"], now()/1000)
        except (ValueError, TypeError, OverflowError, OSError):
            raise Conflict("请重新选择五份快照，只提交生成时间与人数。") from None
        if service.check() is not book or getattr(service.host, "personal_space", False) is not True:
            raise Refusal("DISCUSSION_GRANT_REVOKED")
        return dict(version=1, actionAllowed=False, liveDispatch=False, report=report)
    check(body is None or body in ({},{"op":"stop"},{"op":"refresh"}) or
          (type(body) is dict and set(body)=={"op","scope"} and body["op"] in ("start","status")
           and isinstance(body["scope"],str)), "请核对本机保鲜操作。")
    op = (body or {}).get("op")
    service.check()
    root = getattr(service.host.workbench,"legacy_source",None)
    result = dict(version=1, actionAllowed=False, liveDispatch=False, connected=root is not None)
    if root is None:
        if watch:
            with watch.lock:
                watch.cancel()
                watch._reset()
        check(op not in ("start","status"), "尚未选择本机快照目录。")
        result.update(readAt=now(), watching=False)
    else:
        if type(root) is Selection:
            result["selection"] = True
        # All views and the optional worker share the same reduced cache.
        with _INIT:
            if not hasattr(service,"source_watch"):
                service.source_watch = _Watch()
            watch = service.source_watch
        with watch.lock:
            active = watch._active()
            if op == "stop":
                watch.cancel()
            result.update(watch.sample(service,root,expected=body["scope"] if op in ("start","status") else None,
                                       observe=op=="status"))
            if op == "start":
                check(watch.ticket == body["scope"], "快照目录已变化，请重新核对。")
                if not watch._active():
                    watch._start(service, root, result)
            result["monitor"] = watch._monitor()
            changed = active != result["monitor"]["active"]
            stopped = watch.worker if not result["monitor"]["active"] else None
        if stopped and stopped.ident is not None:
            stopped.join()
        if changed:
            service.changed()
    service.check()
    if getattr(service.host.workbench,"legacy_source",None)!=root or getattr(service.host,"personal_space",False) is not True:
        raise Refusal("DISCUSSION_GRANT_REVOKED")
    return result

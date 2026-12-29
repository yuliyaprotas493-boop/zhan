"""Read-only sampling, optionally continued by this personal service until stopped."""
from collections import deque
import logging
import os
import re
from secrets import token_hex
from threading import Event, Lock, Thread

from batch2_protocol import Refusal
from .channel_desk import _at as _instant, _rows, _text
from .dialogue_store import check, now
from .legacy_source import LegacyInvalid, read_snapshot, source_directory


# The age limit concerns the document, not a person or a request in its history.
# Ledger and getQueue have no collection clock. Never substitute a file mtime.
_FILES = {
    "ledger": ("频道任务账本", "channel-tasks.json", None, None, None),
    "export": ("频道任务导出", "console-attention.json", "generated_at", 120, None),
    "queue": ("消息队列", "queue.json", "generatedAt", 120, None),
    "context": ("会话用量", "context-live.json", "generatedAt", 600, "context_guard"),
    "quota": ("额度", "quota-live.json", "fetched_at", 900, "refresh"),
    "cost": ("费用", "cost-live.json", "generatedAt", 900, "cost_refresh"),
    "search": ("实时搜查", "realtime-search-live.json", "generatedAt", 300, "realtime_search"),
    "loop": ("快照循环", "snapshot-loop-live.json", "lastOkAt", 120, "snapshot_loop"),
    "probe": ("旧版巡检", "freshness-live.json", "at", 300, "freshness_probe"),
}
_CHECKS = {
    "sessions":"会话", "feed":"动态", "mirror":"会话副本", "snapshot":"总览快照", "published":"已发布快照",
    "snapshotLoop":"快照循环", "snapshotLoopStale":"快照循环报告过期", "quota":"额度", "dashboard":"仪表盘",
    "seatBindings":"席位绑定", "context":"会话用量", "botQuota":"席位额度", "sessionsFormat":"会话格式",
    "runningConsistency":"会话和动态人数", "snapshotConsistency":"快照人数", "mirrorConsistency":"副本同步",
    "singleWriter":"采集器数量", "workers":"在岗登记", "workersVsSessions":"在岗和会话人数",
    "zeroRunningWithActivity":"有活动但无在岗登记", "unregisteredActivity":"未登记的活动",
    "spaceDb":"空间存储", "spaceDb.dashboard":"空间仪表盘", "spaceDb.sansheng":"空间分工",
}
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
    return name if re.fullmatch(r"[一-龥A-Za-z0-9（）() ·_-]+", name) else ""


def _search(data):
    _require(data.get("schema") == "console-realtime-search/v1")
    sources, names = [], set()
    for i, src in enumerate(_list(data.get("sources"))):
        # realtime_public omits URLs, titles, error bodies and diffs. Do the
        # same even when a detailed local export is provided under this name.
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
        sources.append(dict(name=name or f"搜查源 {i+1}", status=status, at=_at(src.get("lastCheckedAt")),
                            ttl=max(interval*3, 1800) if interval and interval < 2**31 else 3600,
                            stale=src.get("stale") is True, items=_count(src.get("items")), fails=fails))
    events = _list(data.get("events"), 10000)
    changes = []
    for event in reversed(events[-100:]):
        name, kind = _safe_name(event.get("source")), event.get("kind")
        changes.append(dict(name=name if name in names else "", at=_at(event.get("at")),
                            kind=kind if kind in ("new_entry", "page_changed", "hub_push") else "unknown"))
    return dict(sources=sources, events=changes, pending=_count(data.get("pending")),
                truncated=len(events)>len(changes) or data.get("eventsTruncated") is True)


def _probe(data):
    _require(data.get("schema") == "freshness-probe/v1" and data.get("level") in _LEVELS)
    checks = []
    for i, item in enumerate(_list(data.get("checks"), 256)):
        level, age = item.get("level"), item.get("ageSec")
        _require(level in _LEVELS and isinstance(item.get("name"), str))
        title = _CHECKS.get(item["name"], f"其他检查 {i+1}")
        seconds = round(age) if type(age) in (int, float) and abs(age)<2**50 else None
        checks.append(dict(name=title, level=level, age=seconds))
    worst = max([data["level"]] + [c["level"] for c in checks], key=_LEVELS.index)
    if not checks and worst == "ok":
        worst = "warn"
    return checks, worst


def _document(key, data):
    """Reduce once per changed file. Never cache the input document itself."""
    _, _, clock, _, writer = _FILES[key]
    stamp = _at(data.get(clock))
    note, failure, warning = "", "", ""
    search, checks = None, []
    if key in ("ledger", "export"):
        mapping = key == "ledger"
        _require((type(data.get("schema_version")) is int and data["schema_version"] == 1)
                 if mapping else data.get("schema") == "console-attention/v1")
        _rows(data.get("channels"), mapping=mapping)
        _rows(data.get("attention"), mapping=mapping)
        tasks = _rows(data.get("tasks"), mapping=mapping)
        note = f"记录了 {len(tasks)} 项任务。"
    elif key == "queue":
        count = len(_rows(data.get("entries")))
        note = f"记录了 {count} 条消息。"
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
    elif key == "probe":
        checks, worst = _probe(data)
        if worst == "alarm":
            failure = "旧版巡检报告异常。"
        elif worst == "warn":
            warning = "旧版巡检有待核对项。"
    if data.get("refreshFailed") or data.get("ok") is False:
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
                valid=envelope_until, search=search, checks=checks, cycle=_at(data.get("lastCycleAt")))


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
        sources.append(dict(name=src["name"], status=status, at=stamp, items=src["items"],
                            fails=src["fails"], reason=reason))
    return dict(doc, sources=sources)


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
    return active, search


def _fingerprint(root, name):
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
        self._reset()

    def _reset(self, scope=None):
        self.scope = scope
        self.ticket = token_hex(16) if scope else None
        self.cycles = self.failures = 0
        self.last_at = self.last_ok = self.recovered = None
        self.cache = {}
        self.seen = set()
        self.previous = {}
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
        if not view["watching"] or any(row["state"] in ("invalid","interrupted") for row in view["rows"]):
            self.failures += 1
        else:
            if self.failures:
                self.recovered = self.last_at
            self.failures = 0
            self.last_ok = self.last_at

    def _run(self, service, root):
        try:
            while not self.halt.wait(_INTERVAL):
                with self.lock:
                    if self.halt.is_set():
                        return
                    service.check()
                    before = self.previous.copy()
                    view = self.sample(service, root, background=True)
                    if self.halt.is_set():
                        return
                    self._beat(view)
                    changed = before != self.previous
                if changed:
                    service.changed()
        except Exception as exc:
            # Invalid documents are per-source states and retry next round.
            # A failed grant or changed directory must end this run instead.
            self.cancel()
            logging.warning("Local source watch stopped (%s)", type(exc).__name__)

    def _start(self, service, root, view):
        check(view["watching"] and not view["error"], "未找到可核对的本机记录。")
        check(not self.worker or not self.worker.is_alive(), "正在停止本机保鲜，请稍后重新开启。")
        # Serialize publication and launch with Dialogue.close setting stopping.
        with service.lock:
            service.check()
            self.halt = Event()
            self.worker = Thread(target=self._run, args=(service,root), name="v9-source-watch", daemon=True)
            self.worker.start()
            self._beat(view)

    def _transition(self, key, name, current, at, reason=""):
        prior = self.previous.get(key)
        if prior is not None and prior != current and prior != "missing":
            self.history.appendleft(dict(name=name, before=prior, after=current, at=at, reason=reason))
        self.previous[key] = current

    def sample(self, service, root, *, background=False, expected=None):
        if (getattr(service.host,"personal_space",False) is not True or
                getattr(service.host.workbench,"legacy_source",None) != root):
            self.cancel()
            raise Refusal("DISCUSSION_GRANT_REVOKED")
        if self.scope and self.scope[0] != root:
            self.cancel()
            self._reset()
        if expected is not None:
            check(expected == self.ticket, "快照目录已变化，请重新核对。")
        try:
            info = source_directory(root).stat()
        except (LegacyInvalid, OSError):
            self.cancel()
            service.check()
            watching = bool(self.seen and self.scope and self.scope[0] == root)
            if watching:
                self._transition("root","快照目录","interrupted",now())
            return dict(readAt=now(), watching=watching, rows=[], checks=[], search=None, history=[],
                        error="无法核对快照目录，请检查目录是否仍存在且仅限本人读取。")
        scope = (root, info.st_dev, info.st_ino)
        if scope != self.scope:
            self.cancel()
            check(not background and expected is None, "快照目录发生变化，请重新核对。")
            self._reset(scope)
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
                    os.path.samestat(info, source_directory(root).stat()))
        except (LegacyInvalid, OSError):
            same = False
        if not same:
            self.cancel()
            check(False, "快照目录发生变化，请重新核对。")
        if not background and not self.ticket:
            self.ticket = token_hex(16)
        self.cache = cache
        self._transition("root","快照目录","current",at)
        rows, search = [], None
        for key, (_, doc) in cache.items():
            row, details = _row(key, doc, at, key in self.seen)
            rows.append(row)
            if key=="search":
                search = details
            if row["state"] != "missing":
                self.seen.add(key)
            self._transition(key,row["name"],row["state"],at,row["reason"])
        return dict(readAt=at, watching=bool(self.seen), rows=rows, search=search,
                    checks=cache["probe"][1].get("checks",[]), history=list(self.history), error="")


def handle(service, body):
    watch = getattr(service, "source_watch", None)
    if getattr(service.host,"personal_space",False) is not True:
        if watch:
            watch.cancel()
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    check(body is None or body in ({},{"op":"stop"},{"op":"refresh"}) or
          (type(body) is dict and set(body)=={"op","scope"} and body["op"]=="start"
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
        check(op != "start", "尚未选择本机快照目录。")
        result.update(readAt=now(), watching=False)
    else:
        # All views and the optional worker share the same reduced cache.
        with _INIT:
            if not hasattr(service,"source_watch"):
                service.source_watch = _Watch()
            watch = service.source_watch
        with watch.lock:
            active = watch._active()
            if op == "stop":
                watch.cancel()
            result.update(watch.sample(service, root, expected=body["scope"] if op=="start" else None))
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
    return result

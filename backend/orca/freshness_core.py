"""Shared five-stage checks. No default paths, source discovery or file I/O."""
from datetime import datetime, timezone
import re

STAGES = ("sessions", "feed", "mirror", "snapshot", "published")


def parse_ts(v):
    if not isinstance(v, str) or not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def probe(docs, now, max_age, add, *, paths=None, modified=None, extra=None):
    """Run the original checks, allowing the host to insert ancillary checks in order."""
    if paths is None:
        paths = {name: name for name in STAGES}

    def age_check(name, path, doc, ts_keys, alarm_age):
        """返回 (生成时间 epoch 或 None)。"""
        if doc is None:
            add(name, "alarm", f"{path} 读不到")
            return None
        ts = None
        for k in ts_keys:
            ts = parse_ts(doc.get(k))
            if ts is not None:
                break
        if ts is None:
            try:
                if modified is None:
                    add(name, "alarm", "没有可核对的生成时间")
                    return None
                ts = modified(path)
                add(name, "warn", "文件里没有生成时间, 只能看 mtime", ageSec=round(now - ts, 1))
                return ts
            except OSError:
                add(name, "alarm", "没有生成时间且文件不存在")
                return None
        age = now - ts
        if age < -5:
            add(name, "alarm", f"生成时间在未来 {round(-age)} 秒, 时钟/版式有问题",
                ageSec=round(age, 1))
        elif age > alarm_age:
            add(name, "alarm", f"数据已过期 {round(age)} 秒 (上限 {alarm_age} 秒), 供给断了",
                ageSec=round(age, 1))
        else:
            add(name, "ok", f"新鲜, {round(age)} 秒前生成", ageSec=round(age, 1))
        return ts

    s_ts = age_check("sessions", paths["sessions"], docs["sessions"],
                     ["generatedAt"], max_age)
    f_ts = age_check("feed", paths["feed"], docs["feed"],
                     ["updatedAt", "generatedAt"], max_age)
    m_ts = age_check("mirror", paths["mirror"], docs["mirror"],
                     ["generatedAt"], max_age)
    age_check("snapshot", paths["snapshot"], docs["snapshot"],
              ["generatedAt"], max_age)
    age_check("published", paths["published"], docs["published"],
              ["generatedAt"], max_age)
    if extra is not None:
        extra(age_check)

    # 版式与人数一致性
    counts = (docs["sessions"] or {}).get("counts") or {}
    s_run = counts.get("running")
    if docs["sessions"] is not None:
        if "unverified" not in counts or "active" not in counts:
            add("sessionsFormat", "alarm",
                "sessions 缺 unverified/active 字段 = 旧链版式, "
                "疑似旧 collector 抢写污染 (时间戳新也不可信)")
        else:
            add("sessionsFormat", "ok", "新链版式 (含 unverified/active)")
    feed_run = ((docs["feed"] or {}).get("dataStatus") or {}).get("running")
    if s_run is not None and feed_run is not None:
        same_round = (s_ts is not None and f_ts is not None
                      and abs(s_ts - f_ts) <= 35)
        if s_run == feed_run:
            add("runningConsistency", "ok",
                f"sessions 与 feed 在干人数一致 = {s_run}")
        elif same_round:
            add("runningConsistency", "alarm",
                f"同轮生成但人数对不上: sessions={s_run} feed={feed_run}")
        else:
            add("runningConsistency", "warn",
                f"人数暂不一致 sessions={s_run} feed={feed_run} "
                f"(生成时间差超过一轮, 下一轮再看)")
    snap_run = ((docs["snapshot"] or {}).get("working") or {}).get("sessionsRunning")
    if s_run is not None and snap_run is not None and snap_run != s_run:
        add("snapshotConsistency", "warn",
            f"快照在干人数 {snap_run} 与 sessions {s_run} 不一致 "
            f"(快照晚一轮属正常, 持续不一致才算断)")
    if s_ts is not None and m_ts is not None and abs(s_ts - m_ts) > 35:
        add("mirrorConsistency", "warn",
            f"镜像与 sessions 生成时间差 {round(abs(s_ts - m_ts))} 秒, 超过一轮")

    return s_ts, counts, s_run


_INSTANT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                      r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])")
_NUMBERS = {"sessions": ("counts", ("running", "active", "unverified")),
            "feed": ("dataStatus", ("running",)),
            "snapshot": ("working", ("sessionsRunning",))}


def project(stage, doc):
    """Only the generation clock and aggregate counters reach the local service."""
    if stage not in STAGES or type(doc) is not dict:
        raise ValueError("invalid stage")
    result = {}
    for key in (("updatedAt", "generatedAt") if stage == "feed" else ("generatedAt",)):
        value = doc.get(key)
        if type(value) is str and _INSTANT.fullmatch(value) and parse_ts(value) is not None:
            result[key] = value
            break
    if stage in _NUMBERS:
        group, fields = _NUMBERS[stage]
        raw = doc.get(group)
        if type(raw) is dict:
            counts = {k: raw[k] for k in fields if type(raw.get(k)) is int and 0 <= raw[k] < 2**53}
            if counts:
                result[group] = counts
    return result


def evaluate(samples, now):
    """One private five-file reading. No mtime fallback or process inspection."""
    if type(samples) is not dict or samples.keys() != set(STAGES):
        raise ValueError("missing stages")
    docs = {k: project(k, samples[k]) for k in STAGES}
    if samples != docs:
        raise ValueError("unexpected data")
    checks = []

    def add(name, level, _detail=None, *, ageSec=None):
        item = dict(name=name, level=level)
        if ageSec is not None:
            item["ageSec"] = ageSec
        checks.append(item)

    limit = 120
    probe(docs, now, limit, add)
    running = {k: docs[k].get(group, {}).get(fields[0])
               for k, (group, fields) in _NUMBERS.items()}
    if None in running.values():
        add("runningUnknown", "warn")
    add("writerUnverified", "warn")
    return dict(schema="freshness-probe/v1", scope="local-five/v1",
                at=datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                maxAgeSec=limit, running=running, checks=checks,
                level="alarm" if any(c["level"] == "alarm" for c in checks) else "warn")

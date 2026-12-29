"""Read-only activity in the current discussion partition, by turn start time."""
from json import loads
import re

from .dialogue_store import PAGE, check, identifier, now

_DAY = 86_400_000
_FILTER = "请核对日期、成员和话题。"
_STATES = ("answered", "queued", "running", "unknown", "cancelled")


def _filters(body):
    if body is None:
        end = now() + 1
        body = dict(start=end - 7*_DAY, end=end)
    check(isinstance(body, dict) and {"start", "end"} <= set(body)
          <= {"start", "end", "actor", "room", "before", "contributions"}, _FILTER)
    check(type(body.get("contributions", False)) is bool, _FILTER)
    start, end = body["start"], body["end"]
    check(type(start) is type(end) is int and 0 <= start < end < 2**53
          and end-start <= 8*_DAY, "一次最多查看八天的记录。")
    if "before" in body:
        check(type(body["before"]) is int and 0 < body["before"] < 2**53, _FILTER)
    if "room" in body:
        check(identifier(body["room"]), _FILTER)
    if "actor" in body:
        check(isinstance(body["actor"], str) and re.fullmatch(r"mem_[0-9a-f]{24}(?:[0-9a-f]{8})?", body["actor"]), _FILTER)
    return body


# The same predicate covers both the page and the totals. A participant in a
# room is not necessarily a responder on a given turn.
def _scope(filters):
    where = "t.at>=:start AND t.at<:end"
    if "room" in filters:
        where += " AND t.room=:room"
    join = "w.turn=t.id"
    if "actor" in filters:
        where += " AND EXISTS(SELECT 1 FROM dialogue_work a WHERE a.turn=t.id AND a.actor=:actor)"
        join += " AND w.actor=:actor"
    return where, join


# A missing receipt, including a partial one, is never a measurement of zero.
_USAGE = """w.status='answered' AND json_valid(w.result) AND
    json_type(w.result,'$.prompt')='integer' AND json_extract(w.result,'$.prompt')>0 AND
    json_type(w.result,'$.completion')='integer' AND json_extract(w.result,'$.completion')>0 AND
    json_type(w.result,'$.elapsedMs')='integer' AND json_extract(w.result,'$.elapsedMs')>=0"""


def _summary(db, filters, where, join):
    totals = db.execute(f"""
        SELECT count(*),count(CASE WHEN mode='note' THEN 1 END),count(CASE WHEN mode='lookup' THEN 1 END)
        FROM dialogue_turns t WHERE {where}""", filters).fetchone()
    result = dict(zip(("turns", "notes", "lookups"), totals))
    result.update(dict.fromkeys(_STATES, 0))
    result.update(measured=0, prompt=None, completion=None, elapsedMs=None)
    rows = db.execute(f"""
        SELECT state,count(*),count(receipt),sum(json_extract(receipt,'$.prompt')),
               sum(json_extract(receipt,'$.completion')),sum(json_extract(receipt,'$.elapsedMs'))
        FROM (SELECT w.status state,CASE WHEN {_USAGE} THEN w.result END receipt
              FROM dialogue_turns t JOIN dialogue_work w ON {join} WHERE {where})
        GROUP BY state""", filters)
    for state, count, measured, prompt, completion, elapsed in rows:
        check(state in _STATES, "暂时无法核对回复记录。")
        result[state] = count
        if state == "answered":
            result.update(measured=measured, prompt=prompt, completion=completion, elapsedMs=elapsed)
    return result


def _contributions(db, filters, where, join):
    # Keep the latest assigned name even if the member was renamed or retired.
    # The one current mark per (turn, actor) cannot multiply a job's usage.
    rows = db.execute(f"""
        WITH jobs AS (
            SELECT w.job,w.actor,w.status,t.mode,m.rating,CASE WHEN {_USAGE} THEN w.result END receipt
            FROM dialogue_turns t JOIN dialogue_work w ON {join}
            LEFT JOIN dialogue_marks m ON m.turn=w.turn AND m.actor=w.actor AND w.status='answered'
            WHERE {where}
        )
        SELECT actor,(SELECT json_extract(profile,'$.name') FROM dialogue_work WHERE job=latest),
               assigned,named,answered,queued,running,unknown,cancelled,useful,verify,measured,prompt,completion,elapsed
        FROM (
            SELECT actor,max(job) latest,count(*) assigned,sum(mode IN ('ask','named')) named,
                   sum(status='answered') answered,sum(status='queued') queued,sum(status='running') running,
                   sum(status='unknown') unknown,sum(status='cancelled') cancelled,
                   count(CASE WHEN rating='useful' THEN 1 END) useful,count(CASE WHEN rating='check' THEN 1 END) verify,
                   count(receipt) measured,sum(json_extract(receipt,'$.prompt')) prompt,
                   sum(json_extract(receipt,'$.completion')) completion,sum(json_extract(receipt,'$.elapsedMs')) elapsed
            FROM jobs GROUP BY actor
        ) ORDER BY latest DESC""", filters)
    keys = ("actor", "name", "assigned", "named", *_STATES, "useful", "check", "measured",
            "prompt", "completion", "elapsedMs")
    return [dict(zip(keys, row)) for row in rows]


def _page(db, filters, where, join):
    # Page the turns first, so a group response is never split at a boundary.
    if "before" in filters:
        where += " AND t.rowid<:before"
    rows = db.execute(f"""
        WITH page AS (
          SELECT t.rowid seq,t.id,t.room,t.turn,t.at,t.mode,
                 CASE WHEN t.mode!='note' THEN substr(t.text,1,80) END excerpt
          FROM dialogue_turns t WHERE {where} ORDER BY t.rowid DESC LIMIT :size
        )
        SELECT t.seq,t.room,t.turn,t.at,t.mode,t.excerpt,r.kind,r.title,
               json_extract(r.people,'$[0]'),CASE WHEN f.mode!='note' THEN substr(f.text,1,32) END,
               json_extract(w.profile,'$.name'),w.status,w.model,CASE WHEN {_USAGE} THEN w.result END
        FROM page t JOIN dialogue_rooms r ON r.id=t.room
        JOIN dialogue_turns f ON f.room=t.room AND f.turn=1
        LEFT JOIN dialogue_work w ON {join} ORDER BY t.seq DESC,w.job""", dict(filters, size=PAGE+1))
    page = {}
    for seq, room, turn, at, mode, excerpt, kind, title, first, topic, name, state, model, receipt in rows:
        if seq not in page:
            if len(page) == PAGE:
                return list(page.values()), next(reversed(page))
            page[seq] = dict(room=room, turn=turn, at=at, mode=mode, excerpt=excerpt, kind=kind,
                             topic=title or topic, direct=first if kind == "direct" else None, jobs=[])
        if state:
            values = loads(receipt) if receipt else {}
            page[seq]["jobs"].append(dict(name=name, state=state, model=model, prompt=values.get("prompt"),
                                           completion=values.get("completion"), elapsedMs=values.get("elapsedMs")))
    return list(page.values()), None


def handle(host, body):
    with host.deliberations._db() as db:
        filters = _filters(body)
        where, join = _scope(filters)
        summary = _summary(db, filters, where, join)
        rows, before = _page(db, filters, where, join)
        result = dict(version=1, actionAllowed=False, start=filters["start"], end=filters["end"],
                      summary=summary, rows=rows, next=before)
        if filters.get("contributions"):
            result["contributions"] = _contributions(db, filters, where, join)
        return result

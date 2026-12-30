"""Fixed, local journal reports. No goal intake, model, script or external scheduler."""
from datetime import datetime, timedelta, timezone
from json import loads
import logging
import re
import threading

from batch2_protocol import Refusal, digest
from . import dialogue_incidents, room_context
from .dialogue_board import _CURRENT
from .dialogue_store import check, encode, identifier, now

_BEIJING = timezone(timedelta(hours=8))
_HOUR = 3_600_000
_ACTIVE = ("active", "candidate")
_KINDS = ("todos", "review", "lead")
_HISTORY = 10


def _period(rule):
    if rule["type"] == "interval":
        return rule["hours"] * _HOUR
    return (168 if rule["type"] == "weekly" else 24) * _HOUR


def _first(rule, at):
    if rule["type"] == "interval":
        return at + _period(rule)
    current = datetime.fromtimestamp(at/1000, _BEIJING)
    hour, minute = map(int, rule["time"].split(":"))
    slot = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if rule["type"] == "weekly":
        slot += timedelta(days=(rule["day"]-current.isoweekday()) % 7)
    start = int(slot.timestamp()*1000)
    return start if start > at else start + _period(rule)


def _validate(body):
    check(isinstance(body, dict) and isinstance(body.get("actor"), str))
    if "action" not in body:
        check(set(body) == {"actor"} or set(body) == {"actor", "preview"} and body["preview"] == "lead")
        return
    action = body["action"]
    check(action in ("save","enable","pause","run"))
    check(set(body) == {"actor","kind","action","requestId","stamp"} | ({"schedule"} if action=="save" else set())
          and body["kind"] in _KINDS and identifier(body["requestId"])
          and isinstance(body["stamp"],str) and re.fullmatch("[0-9a-f]{64}",body["stamp"]))
    if action != "save":
        return
    rule = body["schedule"]
    check(isinstance(rule, dict) and rule.get("type") in ("daily","weekly","interval"))
    if rule["type"] == "interval":
        check(set(rule)=={"type","hours"} and type(rule["hours"]) is int and 1<=rule["hours"]<=168,
              "请选择 1 到 168 小时的间隔。")
    else:
        weekly = rule["type"]=="weekly"
        check(set(rule)==({"type","time","day"} if weekly else {"type","time"})
              and isinstance(rule["time"],str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",rule["time"])
              and (not weekly or type(rule["day"]) is int and 1<=rule["day"]<=7), "请核对北京时间和星期。")


def _exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='member_routines'").fetchone()


def _setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS member_routines (
        actor TEXT NOT NULL, kind TEXT NOT NULL, rule TEXT NOT NULL, due INTEGER,
        revision INTEGER NOT NULL, request TEXT UNIQUE NOT NULL, binding TEXT NOT NULL,
        PRIMARY KEY(actor,kind))""")
    db.execute("""CREATE TABLE IF NOT EXISTS member_routine_runs (
        n INTEGER PRIMARY KEY, actor TEXT NOT NULL, kind TEXT NOT NULL, result TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS routine_history ON member_routine_runs(actor,kind,n DESC)")


# Return only the registered task, reply status or assignment counts. No chat,
# quoted material, notes, model outputs or other members' preference fields.
_TITLE = """substr(coalesce(nullif(l.alias,''),nullif(r.title,''),
    CASE r.kind WHEN 'group' THEN '群聊' WHEN 'swarm' THEN '研讨' ELSE '单聊' END),1,40)"""
_REPORTS = {
    "todos": f"""SELECT count(*) OVER(), {_TITLE}, l.archived,
        substr(json_extract(b.data,'$.text'),1,80)
        FROM dialogue_board b JOIN dialogue_rooms r ON r.id=b.room
        LEFT JOIN dialogue_labels l ON l.room=r.id
        WHERE json_extract(b.data,'$.done')=0 AND json_extract(b.data,'$.person')=? AND {_CURRENT}
        ORDER BY b.rowid DESC LIMIT 10""",
    "review": f"""SELECT count(*) OVER(), {_TITLE}, l.archived,
        '第 '||t.turn||' 轮 · '||CASE w.status WHEN 'unknown' THEN '结果待核'
            WHEN 'cancelled' THEN '已取消' ELSE '标记待核实' END
        FROM dialogue_work w JOIN dialogue_turns t ON t.id=w.turn JOIN dialogue_rooms r ON r.id=t.room
        LEFT JOIN dialogue_labels l ON l.room=r.id
        LEFT JOIN dialogue_marks m ON m.turn=t.id AND m.actor=w.actor
        WHERE w.actor=? AND ({{pending}} OR (w.status='answered' AND m.rating='check'))
        ORDER BY w.job DESC LIMIT 10"""
}


def _pending(db):
    interrupted = dialogue_incidents._INTERRUPTED
    if dialogue_incidents._installed(db):
        interrupted += " AND NOT EXISTS(SELECT 1 FROM dialogue_incident_log a WHERE a.job=w.job)"
    return interrupted


def _prior_readings(db, rooms):
    # An incomplete newer answer cannot trigger a decision based on an older reading.
    if not rooms:
        return {}
    prior = {}
    for room, *work in db.execute("""SELECT t.room,w.job,t.turn,w.finished,w.profile,w.model,w.result
            FROM dialogue_work w JOIN dialogue_turns t ON t.id=w.turn
            WHERE w.status='answered' AND t.room IN (SELECT value FROM json_each(?))
            ORDER BY w.job DESC""", (encode(list(rooms)),)):
        if room not in prior and work[0] < rooms[room]:
            reading, reason = room_context._measurement(*work)
            if not reason:
                prior[room] = reading
                if len(prior) == len(rooms):
                    break
    return prior


def _lead(db, actor):
    groups = db.execute(f"""SELECT r.id,r.kind,{_TITLE},json_array_length(r.people),
            (SELECT count(*) FROM dialogue_board b
            WHERE b.room=r.id AND json_extract(b.data,'$.done')=0 AND {_CURRENT})
        FROM dialogue_rooms r LEFT JOIN dialogue_labels l ON l.room=r.id
        WHERE r.kind IN ('group','swarm') AND coalesce(l.archived,0)=0 AND
          coalesce((SELECT json_extract(data,'$.person') FROM dialogue_board
            WHERE room=r.id AND subject='lead' ORDER BY n DESC LIMIT 1),json_extract(r.people,'$[0]'))=?
        ORDER BY r.updated DESC,r.rowid DESC""", (actor,)).fetchall()
    if not groups:
        return []
    rooms = {g[0] for g in groups}
    context = {r["room"]:r for r in room_context._rows(db) if r["room"] in rooms}
    prior = _prior_readings(db, {room:r["reading"]["job"] for room,r in context.items()
                                 if r["reading"] and r["reason"]})
    counts = {room:values for room,*values in db.execute(f"""
        SELECT t.room,count(CASE WHEN w.status='answered' THEN 1 END),
            max(CASE WHEN w.status='answered' THEN t.turn END),
            count(CASE WHEN w.status!='answered' THEN 1 END),
            max(CASE WHEN w.status!='answered' THEN t.turn END)
        FROM dialogue_turns t JOIN dialogue_work w ON w.turn=t.id
        LEFT JOIN dialogue_marks m ON m.turn=t.id AND m.actor=w.actor
        WHERE t.room IN (SELECT value FROM json_each(?))
          AND ({_pending(db)} OR (w.status='answered' AND m.rating='check'))
        GROUP BY t.room""", (encode(list(rooms)),))}
    rows = []
    for room,kind,title,people,tasks in groups:
        checks,marked,incidents,interrupted = counts.get(room,(0,None,0,None))
        row = context[room]
        name = "群聊" if kind=="group" else "蜂群"
        line = (f"{name} · {title}　{people} 人，未结待办 {tasks} 项\n"
                f"待核对回复 {checks} 条，未确认中断 {incidents} 条。")
        reading = prior.get(room) if row["reason"] else row["reading"]
        if row["progress"]:
            line += row["progress"]+"。"
        if row["reason"]:
            line += "当前水位未知，"+row["reason"]+"。"
        if reading:
            used, window = reading["prompt"]+reading["completion"], reading["window"]
            threshold = row["state"]["threshold"]
            # Compare exact counts before truncating for display.
            tenth = used*1000//window
            pct = f"{tenth/10:g}" if tenth else "<0.1"
            level = "达到" if used*100 >= threshold*window else "低于"
            line += (f"\n最近实测水位（第 {reading['turn']} 轮）{pct}%"
                     f"（{used} / {window} 词元），{level} {threshold}% 提醒线。")
            if row["pending"]:
                line += "待我定压缩。"
        link = dict(room=room,marked=marked,interrupted=interrupted,meter=reading and reading["turn"])
        rows.append((bool(row["pending"] or checks or incidents), bool(tasks), line, link))
    # Preserve recent-first ordering inside each priority, including ties.
    rows.sort(key=lambda r:r[:2], reverse=True)
    return [dict(line=line,link=link) for _,_,line,link in rows]


def _run(db, actor, kind, at, due=None, skipped=0, *, preview=None):
    result = dict(at=at, due=due, skipped=skipped)
    if kind=="lead":
        rows = _lead(db,actor) if preview is None else preview
        result.update(total=len(rows),lines=[r["line"] for r in rows[:10]],links=[r["link"] for r in rows[:10]])
    else:
        sql = _REPORTS[kind]
        if kind=="review":
            sql = sql.format(pending=_pending(db))
        rows = db.execute(sql,(actor,)).fetchall()
        result.update(total=rows[0][0] if rows else 0,
                      lines=[("已归档 · " if archived else "")+title+"　"+text for _,title,archived,text in rows])
    db.execute("INSERT INTO member_routine_runs(actor,kind,result) VALUES(?,?,?)",(actor,kind,encode(result)))
    # Each routine is a bounded rolling history of snapshots. Source records are never pruned.
    db.execute("""DELETE FROM member_routine_runs WHERE actor=? AND kind=? AND n<
        (SELECT n FROM member_routine_runs WHERE actor=? AND kind=? ORDER BY n DESC LIMIT 1 OFFSET ?)""",
        (actor,kind,actor,kind,_HISTORY-1))


def _stamp(book, actor, kind, revision):
    return digest(["member-routines-v1",book.binding,actor,kind,revision])


def _change(db, book, body, at, preview):
    actor, kind, action = body["actor"], body["kind"], body["action"]
    prior = db.execute("SELECT binding FROM member_routines WHERE request=?",(body["requestId"],)).fetchone()
    if prior:
        check(prior[0] == digest(body),"请求与已保存的操作不一致。")
        return
    row = db.execute("SELECT rule,due,revision FROM member_routines WHERE actor=? AND kind=?",(actor,kind)).fetchone()
    rule,due,rev = row or (None,None,0)
    check(body["stamp"] == _stamp(book,actor,kind,rev),"例程已在别处变更，请刷新核对。")
    check(rule or action=="save", "请先保存例程。")
    if action=="save":
        rule = encode(body["schedule"])
        if due is not None:
            due = _first(body["schedule"],at)
    elif action=="enable":
        check(due is None)
        due = _first(loads(rule),at)
    elif action=="pause":
        check(due is not None)
        due = None
    else:
        _run(db,actor,kind,at,preview=preview)
    db.execute("""INSERT INTO member_routines VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(actor,kind) DO UPDATE SET rule=excluded.rule,due=excluded.due,revision=excluded.revision,
        request=excluded.request,binding=excluded.binding""",
        (actor,kind,rule,due,rev+1,body["requestId"],digest(body)))
    if action != "run":
        from .member_audit import record_routine
        record_routine(db,actor,kind,action,rev+1,at)


def _view(db, book, actor):
    configured = {}
    if _exists(db):
        for kind,rule,due,rev in db.execute("SELECT kind,rule,due,revision FROM member_routines WHERE actor=?",(actor,)):
            history = [loads(row[0]) for row in db.execute("""SELECT result FROM member_routine_runs
                WHERE actor=? AND kind=? ORDER BY n DESC LIMIT ?""",(actor,kind,_HISTORY))]
            configured[kind] = dict(schedule=loads(rule),next=due,stamp=_stamp(book,actor,kind,rev),history=history)
    return {k:configured.get(k) or dict(schedule=None,next=None,stamp=_stamp(book,actor,k,0),history=[]) for k in _KINDS}


def handle(service, body):
    if getattr(service.host,"personal_space",False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    if body == {"op":"overview"}:
        book = service.check()
        profiles = service.profiles()
        scheduler = service.routines
        check(scheduler is not None, "当前未启动本机例程服务。")
        rows = []
        with book._db() as db:
            if _exists(db):
                query = """SELECT actor,kind,rule,due,(SELECT result FROM member_routine_runs r
                    WHERE r.actor=m.actor AND r.kind=m.kind ORDER BY n DESC LIMIT 1)
                    FROM member_routines m ORDER BY actor,kind"""
                for actor,kind,rule,due,result in db.execute(query):
                    person = profiles.get(actor)
                    if not person or kind not in _KINDS:
                        continue
                    run = loads(result) if result else None
                    rows.append(dict(actor=actor,kind=kind,active=person["status"] in _ACTIVE,
                        schedule=loads(rule),next=due,last={k:run[k] for k in ("at","due","total")} if run else None))
        check(service.check() is book, "个人空间已变化，请刷新。")
        return dict(version=1,actionAllowed=False,unavailable=scheduler.failed,rows=rows)
    _validate(body)
    actor = body["actor"]
    book = service.check()
    person = service.profiles().get(actor)
    if not person or person["id"] != actor:
        raise Refusal("DISCUSSION_MEMBER_REQUIRED")
    active = person["status"] in _ACTIVE
    write = "action" in body
    check(active or not write or body["action"]=="pause", "成员已停用，不能运行例程。")
    scheduler = service.routines
    check(scheduler is not None, "当前未启动本机例程服务。")
    with book._db(write=write) as db:
        preview = _lead(db,actor) if body.get("preview")=="lead" or body.get("kind")=="lead" else None
        if write:
            _setup(db)
            _change(db,book,body,now(),preview)
            check(service.profiles().get(actor)==person,"成员状态已变化，请刷新核对。")
        items = _view(db,book,actor)
        if preview is not None:
            items["lead"]["current"] = preview
    if write or scheduler.failed:
        scheduler.start()
    return dict(version=1,actionAllowed=False,actor=actor,active=active,items=items,unavailable=scheduler.failed)


def _tick(service):
    # Re-read the deadline under BEGIN IMMEDIATE. The snapshot and advancement
    # commit together; a competing wake or restart cannot repeat the same slot.
    with service.check()._db(write=True) as db:
        at = now()
        row = db.execute("""SELECT actor,kind,rule,due FROM member_routines
            WHERE due<=? ORDER BY due,actor,kind LIMIT 1""",(at,)).fetchone()
        if not row:
            return
        actor,kind,raw,due = row
        person = service.profiles().get(actor)
        if not person or person["status"] not in _ACTIVE:
            db.execute("UPDATE member_routines SET due=NULL,revision=revision+1 WHERE actor=? AND kind=?",(actor,kind))
            return
        period = _period(loads(raw))
        skipped = (at-due)//period
        slot = due + skipped*period
        _run(db,actor,kind,at,slot,skipped)
        check(service.profiles().get(actor)==person)
        db.execute("UPDATE member_routines SET due=? WHERE actor=? AND kind=?",(slot+period,actor,kind))


class Scheduler:
    """One sleeper only while this personal service has an enabled routine."""
    def __init__(self, service):
        self.service = service
        self.wake = threading.Event()
        self.worker = None
        self.failed = False

    def _next(self):
        with self.service.check()._db() as db:
            if _exists(db):
                return db.execute("SELECT min(due) FROM member_routines").fetchone()[0]
        return None

    def start(self):
        # Called before HTTP admission or with service.lock already held.
        if self.worker:
            self.wake.set()
            return
        try:
            self.failed = False
            if self._next() is not None:
                self.worker = threading.Thread(target=self._loop,name="v9-member-routines",daemon=True)
                self.worker.start()
        except Exception as exc:
            self._fail(exc)

    def _fail(self, exc):
        self.failed = True
        self.worker = None
        logging.warning("Local routines unavailable (%s)",type(exc).__name__)

    def _loop(self):
        service = self.service
        while not service.stopping.is_set():
            with service.lock:
                if service.stopping.is_set():
                    return
                self.wake.clear()
                try:
                    due = self._next()
                    if due is None:
                        self.worker = None
                        return
                    if due <= now():
                        _tick(service)
                        continue
                except Exception as exc:
                    self._fail(exc)
                    return
            # Check the wall clock after suspend/time changes, without polling SQLite.
            while due > now() and not self.wake.wait(min(300,max(0,(due-now())/1000))):
                pass

    def close(self):
        # Dialogue.close sets stopping and releases the service lock before joining.
        self.wake.set()
        worker = self.worker
        if worker:
            worker.join()

"""Owner acknowledgements of interrupted replies. Never mutate work, unread or usage."""
from json import loads

from batch2_protocol import Refusal, digest
from . import dialogue_board, room_context
from .dialogue_store import check, identifier, now, room_lead

_PAGE = 20
_STALE = "原回复、话题或授权已有变化，请刷新后核对。"
_SOURCE = """ FROM dialogue_work w
 JOIN dialogue_turns t ON t.id=w.turn JOIN dialogue_rooms r ON r.id=t.room """
_INTERRUPTED = "w.status IN ('unknown','cancelled')"


def _installed(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dialogue_incident_log'").fetchone()


def count_pending(db):
    """Safe for a home screen opened before the first personal dialogue."""
    if db.execute("""SELECT count(*) FROM sqlite_master WHERE type='table'
                  AND name IN ('dialogue_work','dialogue_turns','dialogue_rooms')""").fetchone()[0] != 3:
        return 0
    seen = " AND NOT EXISTS(SELECT 1 FROM dialogue_incident_log a WHERE a.job=w.job)" if _installed(db) else ""
    return db.execute("SELECT count(*)"+_SOURCE+" WHERE "+_INTERRUPTED+seen).fetchone()[0]


def _scope(db, room):
    if not room:
        return None
    row = db.execute("SELECT kind,people FROM dialogue_rooms WHERE id=?", (room,)).fetchone()
    check(row, _STALE)
    lead = None if row[0]=="direct" else room_lead(db,room,loads(row[1]))
    tasks, assigned = db.execute("""SELECT count(*),count(CASE WHEN json_extract(b.data,'$.person')=? THEN 1 END)
        FROM dialogue_board b WHERE b.room=? AND json_extract(b.data,'$.done')=0 AND """
        +dialogue_board._CURRENT, (lead,room)).fetchone()
    context = room_context._rows(db,room)[0]
    reading = context["reading"]
    meter = None
    if reading and reading.get("window"):
        meter = dict(turn=reading["turn"], used=reading["prompt"]+reading["completion"], window=reading["window"])
    return dict(room=room, lead=lead, tasks=tasks, assigned=assigned, meter=meter,
                compressionPending=context["pending"], reason=context["reason"], progress=context["progress"])


def _query(db,room=None,actor=None):
    # No private input or reply text needed, even for history.
    actions = "dialogue_incident_log" if _installed(db) else "(SELECT NULL job,NULL n,NULL decision,NULL at WHERE 0)"
    source = _SOURCE+" LEFT JOIN "+actions+" a ON a.job=w.job WHERE "+_INTERRUPTED
    args=[]
    if room:
        source+=" AND r.id=?"
        args.append(room)
    if actor:
        source+=" AND w.actor=?"
        args.append(actor)
    return source,args


def _select(db,query,args,session):
    rows=[]
    # Only ordered formats encode an actual lead at the time of delegation.
    # Never infer that role from today's appointment for ask/named replies.
    for row in db.execute("""SELECT w.job,w.turn,w.actor,w.status,w.profile,w.finished,t.room,t.turn,t.mode,t.at,
        t.binding,r.revision,(SELECT max(n) FROM dialogue_board b WHERE b.room=t.room),
        (SELECT version FROM dialogue_labels l WHERE l.room=t.room),
        CASE WHEN t.mode='brief' THEN (SELECT max(job) FROM dialogue_work c WHERE c.turn=w.turn)
             WHEN t.mode IN ('each','relay') THEN (SELECT min(job) FROM dialogue_work c WHERE c.turn=w.turn)
        END,a.n,a.decision,a.at""" +query,args):
        job,key,actor,status,profile,finished,room,turn,mode,start,_,_,_,_,leader,n,decision,at=row
        person=loads(profile)
        check(person["id"]==actor and mode in ("each","relay","brief","ask","named","roundtrip"),_STALE)
        rows.append(dict(job=job,room=room,turn=turn,actor=actor,name=person["name"],mode=mode,
                         lead=leader==job,state=status,registered=start,finished=finished,
                         proof=None if n else digest(["incident-v1",session,*row[:-3]]),
                         n=n,decision=decision,at=at))
    return rows


def _list(db,body,session):
    check(set(body)<={"op","room","history","actor","before"})
    room,actor=body.get("room"),body.get("actor")
    history,before=body.get("history",False),body.get("before",2**53-1)
    check(("room" not in body or identifier(room)) and type(history) is bool and
          type(before) is int and 0<before<2**53 and
          ("actor" not in body or isinstance(actor,str) and 0<len(actor)<=128))
    source,args=_query(db,room,actor)
    total,done=db.execute("SELECT count(*),count(a.job)"+source,args).fetchone()
    order="a.n" if history else "w.job"
    selected=source+(" AND a.n IS NOT NULL" if history else " AND a.n IS NULL")
    rows=_select(db, selected+f" AND {order}<? ORDER BY {order} DESC LIMIT ?", (*args,before,_PAGE+1),session)
    more=len(rows)>_PAGE
    rows=rows[:_PAGE]
    return dict(rows=rows,history=history,pending=total-done,settled=done,scope=_scope(db,room),
                next=rows[-1]["n" if history else "job"] if more else None)


def _settle(db,body,session):
    check(set(body)=={"op","room","job","session","proof","decision"} and
          identifier(body["room"]) and type(body["job"]) is int and 0<body["job"]<2**53)
    check(body["session"]==session,_STALE)
    db.execute("""CREATE TABLE IF NOT EXISTS dialogue_incident_log (
        n INTEGER PRIMARY KEY, job INTEGER UNIQUE NOT NULL, decision TEXT NOT NULL, at INTEGER NOT NULL)""")
    source,args=_query(db,body["room"])
    rows=_select(db,source+" AND w.job=? AND a.n IS NULL",(*args,body["job"]),session)
    check(len(rows)==1 and rows[0]["proof"]==body["proof"],_STALE)
    row=rows[0]
    decision=body["decision"]
    check(decision in ("no_retry","checked" if row["state"]=="unknown" else "stopped"))
    at=now()
    n=db.execute("INSERT INTO dialogue_incident_log(job,decision,at) VALUES(?,?,?)",
                 (row["job"],decision,at)).lastrowid
    return dict(row={**row,"n":n,"at":at,"decision":decision,"proof":None})


def handle(service,body):
    if getattr(service.host,"personal_space",False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    check(isinstance(body,dict) and body.get("op") in ("list","settle"))
    write=body["op"]=="settle"
    with service.lock:
        session=service.revision
        with service.check()._db(write=write) as db:
            result=(_settle if write else _list)(db,body,session)
            service.check()
            check(service.revision==session,_STALE)
        service.check()
        if write:
            service.changed()
        return dict(version=1,actionAllowed=False,session=session,**result)

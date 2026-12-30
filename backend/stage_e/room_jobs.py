"""Personal reply queue. A read-only projection of the original jobs, never a second scheduler."""
from json import loads

from batch2_protocol import Refusal
from .dialogue_store import MAX_PEOPLE, check, identifier
from .room_handoffs import _quote

_STATES = ("queued", "running", "answered", "unknown", "cancelled")
_PAGE = 16
_END = 2**53 - 1
_SCOPE = """ FROM dialogue_work w JOIN dialogue_turns t ON t.id=w.turn
    JOIN dialogue_rooms r ON r.id=t.room
    WHERE NOT EXISTS(SELECT 1 FROM dialogue_links l WHERE l.room=r.id)"""
_BROKEN = "这轮分工和原话题不一致，请打开话题核对。"


def _turn(db, key, expected):
    # Read the actor and order from the sealed assignment, not the current lead.
    room, turn, at, mode, quote, revision, raw = db.execute("""
        SELECT t.room,t.turn,t.at,t.mode,t.quote,r.revision,r.people
        FROM dialogue_turns t JOIN dialogue_rooms r ON r.id=t.room WHERE t.id=?""", (key,)).fetchone()
    people = loads(raw)
    check(identifier(room) and 0 < turn <= revision and at > 0 and
          mode in ("ask","named","each","relay","brief","roundtrip") and
          isinstance(people,list) and 0 < len(people) <= MAX_PEOPLE, _BROKEN)
    rows = db.execute("""SELECT job,actor,status,json_extract(profile,'$.id'),
            json_extract(profile,'$.name'),finished,
            CASE WHEN status='answered' THEN length(json_extract(result,'$.text')) ELSE 0 END
        FROM dialogue_work WHERE turn=? ORDER BY job""", (key,)).fetchall()
    check(0 < len(rows) <= len(people) and rows[-1][0]==expected and
          (mode!="roundtrip" or len(rows)==2) and (mode!="ask" or len(rows)==1) and (mode!="brief" or len(rows)>1), _BROKEN)
    members=[]
    for n, (job,actor,state,person,name,finished,reply) in enumerate(rows):
        check(0 < job < _END and person==actor and actor in people and isinstance(name,str) and name and
              state in _STATES and (state!="answered" or reply) and
              ((finished is None) == (state in ("queued","running"))), _BROKEN)
        prior = members if mode in ("relay","roundtrip") or mode=="brief" and n==len(rows)-1 else ()
        members.append(dict(job=job,actor=actor,name=name,state=state,finished=finished,
                            after=[p["job"] for p in prior]))
    origin = _quote(db,room,turn,quote)
    return dict(room=room,turn=turn,at=at,mode=mode,members=members,quoted=origin["turn"] if origin else None)


def handle(service,body):
    if getattr(service.host,"personal_space",False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    check(isinstance(body,dict) and set(body)<={"before","room","state"})
    room = body.get("room")
    state = body.get("state")
    before = body.get("before",_END)
    check(("room" not in body or identifier(room)) and ("state" not in body or state in _STATES)
          and type(before) is int and 0 < before <= _END)
    scope,args = _SCOPE,()
    if room:
        scope += " AND r.id=?"
        args = (room,)
    with service.check()._db() as db:
        counts = dict.fromkeys(_STATES,0)
        for status,n in db.execute("SELECT w.status,count(*)"+scope+" GROUP BY w.status",args):
            check(status in counts,_BROKEN)
            counts[status]=n
        # The cursor is the last job of a whole turn. Applying it before grouping
        # would split a multi-member round and turn its last member into a false lead.
        turns = db.execute("SELECT w.turn,max(w.job)"+scope+"""
            GROUP BY w.turn HAVING max(w.job) < ? AND (? IS NULL OR max(w.status=?)=1)
            ORDER BY max(w.job) DESC LIMIT ?""", (*args,before,state,state,_PAGE+1)).fetchall()
        rows = [_turn(db,key,last) for key,last in turns[:_PAGE]]
        return dict(version=1,actionAllowed=False,room=room,state=state,counts=counts,rows=rows,
                    next=turns[_PAGE-1][1] if len(turns)>_PAGE else None)

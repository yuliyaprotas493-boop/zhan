"""Owner observations for one reply. Never change a member, a grant or signed project learning."""
from json import loads
import re

from batch2_protocol import Refusal, digest
from . import dialogue_store as store, member_preferences as versions
from .dialogue_store import check, identifier
from .seat_documents import _SECRET
from .room_context import excluded

_PAGE = 16
_CHANGED = "原回复、标记或结果已变化，请重新核对。"


def _scope(room,turn,actor):
    return "lesson:"+digest([room,turn,actor])


def _hash(value):
    return isinstance(value,str) and re.fullmatch("[0-9a-f]{64}",value)


def _observation(book, db, topic, after):
    view, head = book._read(db,topic)
    if view["status"]!="open" or view["hidePreview"] or view["needsReview"] or not view["outcomes"]:
        return None
    result = view["outcomes"][-1]
    if (result["source"]!="owner" or result["verified"] is not False or result["impact"]!="confirmed"
            or result["option"]!=view["selected"] or result["at"]<=after or
            any(e["kind"] in ("revise","choose","clear") or
                e["kind"]=="forget" and e["outcomeRevision"]==result["revision"]
                for e in view["history"][result["revision"]:])):
        return None
    return dict(topic=topic,head=head,title=view["text"],**{k:result[k] for k in ("revision","at","option","text")})


def _options(book, db, after, before):
    rows = db.execute("""SELECT topic,max(rowid) seq FROM notes
        WHERE json_extract(body,'$.change.kind')='outcome' AND json_extract(body,'$.at')>?
        GROUP BY topic HAVING seq<? ORDER BY seq DESC LIMIT ?""",(after,before,_PAGE+1)).fetchall()
    options = [o for topic,_ in rows[:_PAGE] if (o:=_observation(book,db,topic,after))]
    return dict(options=options,next=rows[_PAGE-1][1] if len(rows)>_PAGE else None)


def _head(db, scope):
    if versions._exists(db):
        row = db.execute("""SELECT revision,text FROM member_preferences WHERE actor=? AND field='lesson'
                         ORDER BY revision DESC LIMIT 1""",(scope,)).fetchone()
        if row:
            return row[0],loads(row[1])
    return 0,{}


def _status(db, room, turn, actor, book=None, *, enabled=True):
    check(identifier(turn) and isinstance(actor,str) and 0<len(actor)<=128 and actor!="me")
    row = db.execute("""SELECT t.turn,r.people,l.archived FROM dialogue_turns t
        JOIN dialogue_rooms r ON r.id=t.room LEFT JOIN dialogue_labels l ON l.room=r.id
        WHERE t.id=? AND t.room=?""",(turn,room)).fetchone()
    check(row and actor in loads(row[1]),_CHANGED)
    message, = store.turns(db,room,before=row[0]+1,count=1)
    mark = message.get("marks",{}).get(actor)
    reply = next((r for r in message["replies"] if r["actor"]==actor and r["state"]=="answered"),None)
    check(message["id"]==turn and mark and mark["rating"] in ("useful","check") and reply
          and versions._positive(reply["at"]),_CHANGED)
    origin = digest([room,turn,actor,message["text"],reply["text"],reply["at"],reply["model"],mark])
    scope = _scope(room,turn,actor)
    rev, prior = _head(db,scope)
    blocked = ("话题已归档" if row[2] else "成员不可用" if not enabled else
               "原回复已从上下文撤回" if message["turn"] in excluded(db,room) else
               "仍标为待核实" if mark["rating"]=="check" else
               "原回复存在待核对的数值" if reply.get("conflicts") or reply.get("totals",{}).get("attention") else "")
    state = prior.get("kind","pending")
    observation = method = None
    if state=="confirmed":
        ref = prior["source"]
        current = db.execute("SELECT head FROM topics WHERE id=?",(ref["topic"],)).fetchone()
        if current==(ref["head"],) and prior["origin"]==origin and not blocked:
            if book:
                observation = _observation(book,db,ref["topic"],reply["at"])
                check(observation and all(observation[k]==v for k,v in ref.items()),_CHANGED)
            method = prior["method"]
        else:
            state = "stale"
    seal = digest([scope,origin,rev,prior,state,blocked])
    detail = dict(turn=turn,actor=actor,name=reply["name"],number=message["turn"],at=reply["at"],
                  rating=mark["rating"],state=state,blocked=blocked,seal=seal,question=message["text"],
                  answer=reply["text"],method=method,observation=observation)
    return detail,scope,rev,origin


def _change(book,db,body,item,scope,rev,origin):
    check(set(body)=={"room","turn","actor","requestId","version","change"} and identifier(body["requestId"])
          and _hash(body["version"]) and isinstance(body["change"],dict))
    versions._setup(db)
    replay = db.execute("SELECT actor,text FROM member_preferences WHERE request=?",(body["requestId"],)).fetchone()
    if replay:
        check(replay[0]==scope and loads(replay[1])["request"]==digest(body),_CHANGED)
        return
    check(item["seal"]==body["version"],_CHANGED)
    change = body["change"]
    kind = change.get("kind")
    if kind=="confirmed":
        check(not item["blocked"] and item["state"] in ("pending","stale","stopped") and
              set(change)=={"kind","method","source"},"这条回复暂不能作为经验使用。")
        method, source = change["method"], change["source"]
        check(isinstance(method,str) and method.strip()==method and 0<len(method)<=160
              and method.isprintable() and not _SECRET.search(method) and method!=item["answer"].strip(),
              "请用自己的话概括做法，限 160 字，不含凭据。")
        check(isinstance(source,dict) and set(source)=={"topic","head","revision"}
              and isinstance(source["topic"],str) and re.fullmatch("d-[0-9a-f]{24}",source["topic"])
              and _hash(source["head"]) and versions._positive(source["revision"]))
        observed = _observation(book,db,source["topic"],item["at"])
        check(observed and all(observed[k]==v for k,v in source.items()),_CHANGED)
    else:
        check(set(change)=={"kind"} and (kind=="reported" and item["state"]!="reported" or
              kind=="rejected" and item["state"] in ("pending","stale","stopped") or
              kind=="stopped" and item["state"]=="confirmed"))
    record = dict(origin=origin,request=digest(body),**change)
    versions._save(db,scope,dict(requestId=body["requestId"],version=body["version"],
                   change=dict(field="lesson",text=store.encode(record))),item["seal"],rev)


def handle(service, body):
    if getattr(service.host,"personal_space",False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    check(isinstance(body,dict) and identifier(body.get("room")))
    room = body["room"]
    before = body.get("before",2**53-1)
    check(versions._positive(before))
    book, people = service.check(), service.profiles()
    result = dict(version=1,actionAllowed=False,liveDispatch=False,room=room)
    write = "change" in body
    def load(turn,actor):
        person = people.get(actor) if isinstance(actor,str) else None
        active = bool(person and person["id"]==actor and person["status"] in versions._EDITABLE)
        return _status(db,room,turn,actor,book,enabled=active)
    with book._db(write=write) as db:
        if "turn" not in body:
            check(set(body)<={"room","before"})
            rows = db.execute("""SELECT m.id,m.turn,m.actor FROM dialogue_marks m
                JOIN dialogue_work w ON w.turn=m.turn AND w.actor=m.actor JOIN dialogue_turns t ON t.id=m.turn
                WHERE m.id<? AND t.room=? AND m.rating IN ('useful','check') AND w.status='answered'
                ORDER BY m.id DESC LIMIT ?""",(before,room,_PAGE+1)).fetchall()
            keys = ("turn","actor","name","number","at","rating","state","blocked")
            items = []
            for _,turn,actor in rows[:_PAGE]:
                row = load(turn,actor)[0]
                items.append({k:row[k] for k in keys})
            return dict(result,rows=items,next=rows[_PAGE-1][0] if len(rows)>_PAGE else None)
        check("actor" in body)
        actor,turn = body["actor"],body["turn"]
        item,scope,rev,origin = load(turn,actor)
        if write:
            _change(book,db,body,item,scope,rev,origin)
            check(service.profiles().get(actor)==people.get(actor),_CHANGED)
            item = load(turn,actor)[0]
        elif "options" in body:
            check(body["options"] is True and set(body)<={"room","turn","actor","options","before"}
                  and not item["blocked"] and item["state"] in ("pending","stale","stopped"))
            result.update(_options(book,db,item["at"],before))
        else:
            check(set(body)=={"room","turn","actor"})
        return dict(result,item=item)


def bind(db, body):
    ref = body["lesson"]
    check(isinstance(ref,dict) and set(ref)=={"turn","actor","seal"} and _hash(ref["seal"]) and
          "document" not in body and body["mode"]=="ask" and ref["actor"]==body["to"]
          and ref["actor"] in body["people"],"仅供原话题本次点名这位成员。")
    item = _status(db,body["room"],ref["turn"],ref["actor"])[0]
    check(item["state"]=="confirmed" and item["seal"]==ref["seal"],_CHANGED)
    db.execute("""CREATE TABLE IF NOT EXISTS member_lesson_refs (
        message TEXT PRIMARY KEY,turn TEXT NOT NULL,actor TEXT NOT NULL,seal TEXT NOT NULL)""")
    db.execute("INSERT INTO member_lesson_refs VALUES(?,?,?,?)",
               (body["requestId"],ref["turn"],ref["actor"],ref["seal"]))


def bound(db,key):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='member_lesson_refs'").fetchone()
                and db.execute("SELECT 1 FROM member_lesson_refs WHERE message=?",(key,)).fetchone())


def material(db,key,person,book):
    if not bound(db,key) or person["status"] not in versions._EDITABLE:
        return None
    row = db.execute("""SELECT t.room,d.turn,d.seal FROM member_lesson_refs d
        JOIN dialogue_turns t ON t.id=d.message JOIN dialogue_work w ON w.turn=d.message AND w.actor=d.actor
        WHERE d.message=? AND d.actor=? AND t.mode='ask' AND w.status IN ('queued','running')""",
        (key,person["id"])).fetchone()
    if row:
        try:
            item = _status(db,row[0],row[1],person["id"],book)[0]
            if item["state"]=="confirmed" and item["seal"]==row[2]:
                return item["method"]
        except (ValueError,TypeError,KeyError):
            return None
    return None

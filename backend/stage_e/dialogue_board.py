"""Private room agreements and reminders. Never grant a role or enqueue a model call."""
from json import loads
import re

from batch2_protocol import digest
from .dialogue_store import check, encode, identifier, now, quotation, room_lead

_PAGE = 16
_OVERVIEW_PAGE = 32
_OPEN = 64
_CURRENT = """NOT EXISTS(SELECT 1 FROM dialogue_board c
    WHERE c.room=b.room AND c.subject=b.subject AND c.n>b.n)"""


def _number(n):
    return type(n) is int and 0 <= n < 2**53


def _text(value, maximum, *, empty=False):
    check(isinstance(value,str) and (empty or value.strip()) and len(value)<=maximum
          and all(c.isprintable() or c in "\r\n\t\u3000\u200d" for c in value),
          f"请使用最多 {maximum} 字的普通文字。")
    return value.strip()


def _task(db,room,key):
    check(identifier(key))
    row = db.execute("""SELECT data FROM dialogue_board
        WHERE room=? AND subject=? ORDER BY n DESC LIMIT 1""",(room,key)).fetchone()
    check(row, "没有在本话题中找到这项待办。")
    return loads(row[0])


def _open(db,room):
    return [dict(loads(raw),key=subject,at=at) for subject,raw,at in db.execute(
        """SELECT subject,data,at FROM dialogue_board b WHERE b.room=?
        AND json_extract(data,'$.done')=0 AND """ + _CURRENT + " ORDER BY n DESC",(room,))]


def _history(db,room,before):
    changes = [dict(n=n,at=at,key=key,current=bool(current),**loads(raw))
               for n,at,key,raw,current in db.execute(
        "SELECT n,at,subject,data,"+_CURRENT+""" FROM dialogue_board b
            WHERE b.room=? AND b.n<? ORDER BY n DESC LIMIT ?""",(room,before,_PAGE+1))]
    return dict(history=changes[:_PAGE],before=changes[_PAGE-1]["n"] if len(changes)>_PAGE else None)


def _change(db,room,people,profiles,change,token):
    kind = change.get("type")
    person = change.get("person")
    if kind in ("lead","todo","edit") and person is not None:
        check(person in people and profiles.get(person,{}).get("status") in ("active","candidate"),
              "只能选本话题中仍可咨询的成员。")
    if kind == "lead":
        check(set(change)=={"type","person"} and person is not None and len(people)>1)
        previous = room_lead(db,room,people)
        check(person != previous,"这位已经是负责人。")
        check(not db.execute("""SELECT 1 FROM dialogue_work w JOIN dialogue_turns t ON w.turn=t.id
            WHERE t.room=? AND w.status IN ('queued','running') LIMIT 1""",(room,)).fetchone(),
              "请等本轮回复结束后再交接。")
        return "lead",dict(type=kind,person=person,previous=previous)
    if kind == "memory":
        check(set(change)=={"type","text"})
        return "memory",dict(type=kind,text=_text(change["text"],1200,empty=True))
    if kind == "todo":
        check(set(change)-{"issueId"}=={"type","text","person","source"})
        source = change["source"]
        if source is not None:
            quote = quotation(db,room,source)
            turn = db.execute("SELECT turn FROM dialogue_turns WHERE id=?",(quote["turn"],)).fetchone()[0]
            source = dict(turn=turn,actor=quote["actor"],name=quote["name"])
        item = dict(type=kind,text=_text(change["text"],1200),person=person,done=False,source=source)
        if "issueId" in change:
            # Opaque provenance only. Never an authorization or a remote outcome.
            check(source is None and type(change["issueId"]) is str and
                  re.fullmatch("[0-9a-f]{64}",change["issueId"]))
            item["issueId"] = change["issueId"]
        key = token
    else:
        key = change.get("key")
        item = _task(db,room,key)
        if kind == "edit":
            check(set(change)=={"type","key","text","person"} and not item["done"])
            item.update(text=_text(change["text"],1200),person=person)
        else:
            check(kind=="done" and set(change)=={"type","key","done"} and type(change["done"]) is bool)
            check(item["done"] != change["done"])
            item["done"] = change["done"]
        item["type"] = kind
    if kind=="todo" or (kind=="done" and not item["done"]):
        check(len(_open(db,room))<_OPEN, f"本话题已有 {_OPEN} 项待办，请先处理一部分。")
    return key,item


def _overview(service, body):
    check(body["overview"] is True and set(body) <= {"overview", "person", "before"})
    before = body.get("before", 2**53-1)
    person = body.get("person")
    check(_number(before) and before > 0)
    check(person is None or (isinstance(person, str) and re.fullmatch(r"mem_[0-9a-f]{24}(?:[0-9a-f]{8})?", person)))
    # Check for a newer event across the full journal, even beyond this cursor
    # or after a reassignment. Never project the original quote or room text.
    scope = """ FROM dialogue_board b JOIN dialogue_rooms r ON r.id=b.room
        LEFT JOIN dialogue_labels l ON l.room=b.room
        WHERE json_extract(b.data,'$.done')=0 AND """ + _CURRENT
    if "person" in body:
        scope += " AND json_extract(b.data,'$.person') IS :person"
    args = dict(person=person, before=before, size=_OVERVIEW_PAGE+1)
    with service.check()._db() as db:
        total = db.execute("SELECT count(*)" + scope, args).fetchone()[0]
        page = db.execute("""SELECT b.rowid,b.room,b.subject,json_extract(b.data,'$.person'),
            substr(json_extract(b.data,'$.text'),1,500),b.at,l.archived,r.revision,
            (SELECT max(n) FROM dialogue_board WHERE room=b.room)""" + scope +
            " AND b.rowid<:before ORDER BY b.rowid DESC LIMIT :size", args).fetchall()
    rows = [dict(room=room,key=key,person=mid,text=text,at=at,archived=bool(archived),revision=rev,boardVersion=n)
            for _,room,key,mid,text,at,archived,rev,n in page[:_OVERVIEW_PAGE]]
    cursor = page[_OVERVIEW_PAGE-1][0] if len(page)>_OVERVIEW_PAGE else None
    return dict(version=1,actionAllowed=False,rows=rows,next=cursor,total=total)


def handle(service,body):
    check(isinstance(body,dict))
    if "overview" in body:
        return _overview(service, body)
    check(identifier(body.get("room")))
    room = body["room"]
    write = "change" in body
    if write:
        check(set(body)=={"room","revision","boardVersion","requestId","change"}
              and identifier(body["requestId"]) and isinstance(body["change"],dict)
              and _number(body["revision"]) and _number(body["boardVersion"]))
    else:
        check(set(body)<={"room","before","probe"} and ("probe" not in body or identifier(body["probe"]))
              and ("before" not in body or
              (_number(body["before"]) and body["before"]>0)))
    profiles = service.profiles() if write and "person" in body["change"] else {}
    with service.check()._db(write=write) as db:
        row = db.execute("""SELECT r.people,r.revision,l.archived,
            (SELECT max(n) FROM dialogue_board WHERE room=r.id) FROM dialogue_rooms r
            LEFT JOIN dialogue_labels l ON l.room=r.id WHERE r.id=?""",(room,)).fetchone()
        check(row, "请先在当前空间中保存话题。")
        people,rev,archived,n = loads(row[0]),row[1],row[2],row[3] or 0
        if write:
            token = body["requestId"]
            prior = db.execute("SELECT binding FROM dialogue_board WHERE token=?",(token,)).fetchone()
            if prior:
                check(prior[0]==digest(body),"这次请求与之前保存的内容不符。")
            else:
                check(not archived,"请恢复话题后再修改。")
                check(rev==body["revision"] and n==body["boardVersion"],
                      "话题已有变化，先刷新再核对。你的草稿仍保留。")
                key,item = _change(db,room,people,profiles,body["change"],token)
                n += 1
                db.execute("INSERT INTO dialogue_board VALUES(?,?,?,?,?,?,?)",
                           (room,n,token,digest(body),key,encode(item),now()))
        result = dict(version=1,actionAllowed=False,boardVersion=n,room=room,
                      **_history(db,room,body.get("before",n+1)))
        if "probe" in body:
            saved = db.execute("SELECT subject,data FROM dialogue_board WHERE room=? AND token=?",
                               (room,body["probe"])).fetchone()
            if saved:
                result["receipt"] = dict(key=saved[0],**loads(saved[1]))
        if "before" not in body:
            memo = db.execute("""SELECT data FROM dialogue_board
                WHERE room=? AND subject='memory' ORDER BY n DESC LIMIT 1""",(room,)).fetchone()
            result.update(tasks=_open(db,room),memory=loads(memo[0])["text"] if memo else "",
                          lead=room_lead(db,room,people),revision=rev,archived=bool(archived))
        return result

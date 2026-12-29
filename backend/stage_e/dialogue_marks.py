"""Private bookmarks and feedback. Link immutable messages, never copy them into a knowledge base."""
from .dialogue_store import check, identifier, quotation

PAGE = 32


def _change(db, body):
    check(set(body) == {"room", "turn", "actor", "version", "saved", "rating"})
    room, turn, actor = body["room"], body["turn"], body["actor"]
    version, saved, rating = body["version"], body["saved"], body["rating"]
    check(identifier(room) and identifier(turn) and isinstance(actor, str) and 0 < len(actor) <= 128)
    check(type(version) is int and 0 <= version < 2**53 and type(saved) is bool)
    check(rating in ("", "useful", "check") and (not rating or actor != "me"))
    # Also verifies actor, status and that the turn belongs to this room.
    quotation(db, room, dict(turn=turn, actor=actor))
    prior = db.execute("SELECT version,saved,rating FROM dialogue_marks WHERE turn=? AND actor=?",
                       (turn,actor)).fetchone() or (0,0,"")
    current = prior[0]
    if prior[1:] != (saved, rating):
        check(current == version, "这条标记已在别处修改，请重新打开原消息核对。")
        current += 1
        db.execute("""INSERT INTO dialogue_marks(turn,actor,version,saved,rating) VALUES(?,?,?,?,?)
                      ON CONFLICT(turn,actor) DO UPDATE SET version=excluded.version,
                      saved=excluded.saved,rating=excluded.rating""", (turn,actor,current,saved,rating))
    return dict(mark=dict(version=current,saved=saved,rating=rating))


def _page(db, body):
    check(not set(body) - {"before","actor","filter"})
    before = body.get("before", 2**53-1)
    actor = body.get("actor")
    kind = body.get("filter","")
    check(type(before) is int and 0 < before < 2**53)
    check(actor is None or (isinstance(actor,str) and 0 < len(actor) <= 128))
    check(kind in ("", "saved", "useful", "check"))
    base = """FROM dialogue_marks m JOIN dialogue_turns t ON t.id=m.turn
        LEFT JOIN dialogue_work w ON w.turn=m.turn AND w.actor=m.actor
        WHERE (:actor IS NULL OR m.actor=:actor) AND (m.actor='me' OR w.status='answered')
        AND (m.saved=1 OR m.rating!='')"""
    args = dict(actor=actor,before=before,kind=kind,size=PAGE+1)
    totals = db.execute("""SELECT count(*),count(CASE WHEN m.saved=1 THEN 1 END),
        count(CASE WHEN m.rating='useful' THEN 1 END),count(CASE WHEN m.rating='check' THEN 1 END) """+base,args).fetchone()
    rows = db.execute("""SELECT m.id,t.room,t.turn,t.at,m.actor,m.saved,m.rating,
        CASE WHEN m.actor='me' THEN '我' ELSE json_extract(w.profile,'$.name') END,
        CASE WHEN m.actor='me' THEN substr(t.text,1,180) ELSE substr(json_extract(w.result,'$.text'),1,180) END """
        +base+""" AND m.id<:before AND (:kind='' OR (:kind='saved' AND m.saved=1) OR m.rating=:kind)
        ORDER BY m.id DESC LIMIT :size""",args).fetchall()
    return dict(counts=dict(zip(("all","saved","useful","check"),totals)),
                rows=[dict(room=room,turn=number,at=at,actor=mid,saved=bool(saved),rating=rating,author=name,excerpt=text)
                      for _,room,number,at,mid,saved,rating,name,text in rows[:PAGE]],
                next=rows[PAGE-1][0] if len(rows)>PAGE else None)


def handle(host,body):
    check(isinstance(body,dict))
    write = "turn" in body
    with host.deliberations._db(write=write) as db:
        result = _change(db,body) if write else _page(db,body)
        return dict(version=1, actionAllowed=False, **result)

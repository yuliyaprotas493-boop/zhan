"""The private conversation journal. The existing owner partition supplies the transaction."""
from collections import Counter
from json import dumps, loads
from time import time_ns
from uuid import UUID, uuid4

from batch2_protocol import digest
from .dialogue_math import discrepancies
from .dialogue_totals import contradictions, cross_check, purchase
from .dialogue_roles import follow_up

ACTIVE = ("queued", "running")
KINDS = ("direct", "group", "swarm")
MODES = ("ask", "roundtrip", "named", "each", "relay", "brief", "note", "lookup")
MAX_PEOPLE = 6
PAGE = 40


class Conflict(ValueError):
    """Safe public failure reason. Never forward SQLite, model or member errors."""


def check(ok, reason="请核对对话对象、内容和当前话题。"):
    if not ok:
        raise Conflict(reason)


def identifier(key):
    try:
        return isinstance(key, str) and str(UUID(key, version=4)) == key
    except ValueError:
        return False


def now():
    return time_ns() // 1_000_000


def encode(data):
    return dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS dialogue_rooms (
        id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, people TEXT NOT NULL,
        revision INTEGER NOT NULL, updated INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS dialogue_turns (
        id TEXT PRIMARY KEY, room TEXT NOT NULL, turn INTEGER NOT NULL, at INTEGER NOT NULL,
        mode TEXT NOT NULL, text TEXT NOT NULL, quote TEXT, record TEXT, binding TEXT NOT NULL,
        UNIQUE(room, turn))""")
    db.execute("""CREATE TABLE IF NOT EXISTS dialogue_work (
        job INTEGER PRIMARY KEY, turn TEXT NOT NULL, actor TEXT NOT NULL, status TEXT NOT NULL,
        profile TEXT NOT NULL, model TEXT NOT NULL, result TEXT, finished INTEGER,
        UNIQUE(turn,actor))""")
    db.execute("CREATE INDEX IF NOT EXISTS dialogue_status ON dialogue_work(status,job)")
    # Only newly delivered replies enter this queue. Opening an existing store
    # never guesses which historical replies the owner had or had not read.
    db.execute("CREATE TABLE IF NOT EXISTS dialogue_unread (job INTEGER PRIMARY KEY)")
    db.execute("CREATE TABLE IF NOT EXISTS dialogue_void (id TEXT PRIMARY KEY)")
    db.execute("""CREATE TABLE IF NOT EXISTS dialogue_links (
        room TEXT PRIMARY KEY, goal TEXT NOT NULL, actor TEXT NOT NULL, UNIQUE(goal,actor))""")
    db.execute("""CREATE TABLE IF NOT EXISTS dialogue_groups (
        group_key TEXT PRIMARY KEY, room TEXT NOT NULL UNIQUE)""")
    db.execute("""CREATE TABLE IF NOT EXISTS dialogue_labels (
        room TEXT PRIMARY KEY, version INTEGER NOT NULL, alias TEXT NOT NULL,
        pinned INTEGER NOT NULL, archived INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS dialogue_marks (
        id INTEGER PRIMARY KEY, turn TEXT NOT NULL, actor TEXT NOT NULL, version INTEGER NOT NULL,
        saved INTEGER NOT NULL, rating TEXT NOT NULL, UNIQUE(turn,actor))""")
    db.execute("""CREATE TABLE IF NOT EXISTS dialogue_origins (
        room TEXT PRIMARY KEY, source TEXT NOT NULL, actor TEXT NOT NULL)""")
    # One journal for private room notes, handoffs and reminders. The subject
    # names a memo, a future lead, or one task. No projection is a second writer.
    db.execute("""CREATE TABLE IF NOT EXISTS dialogue_board (
        room TEXT NOT NULL, n INTEGER NOT NULL, token TEXT UNIQUE NOT NULL,
        binding TEXT NOT NULL, subject TEXT NOT NULL, data TEXT NOT NULL, at INTEGER NOT NULL,
        PRIMARY KEY(room,n))""")
    db.execute("CREATE INDEX IF NOT EXISTS dialogue_subject ON dialogue_board(room,subject,n DESC)")
    # Called once per exclusive launcher. Never resume an unconfirmed inference.
    interrupt(db)


def interrupt(db, turn=None):
    suffix, args = (" AND turn=?", (turn,)) if turn else ("", ())
    db.execute("""UPDATE dialogue_work SET status=CASE status WHEN 'queued' THEN 'cancelled'
        ELSE 'unknown' END, finished=? WHERE status IN ('queued','running')""" + suffix, (now(), *args))


def usage(db, name, limit):
    counts = Counter(dict(db.execute("SELECT status,count(*) FROM dialogue_work GROUP BY status")))
    used = counts["answered"] + counts["unknown"] + counts["running"]
    reserved = counts["queued"]
    prompt, completion = db.execute("""SELECT SUM(json_extract(result,'$.prompt')),
        SUM(json_extract(result,'$.completion')) FROM dialogue_work WHERE status='answered'""").fetchone()
    return dict(model=name, limit=limit, used=used, reserved=reserved, running=counts["running"],
                unknown=counts["unknown"], answered=counts["answered"], prompt=prompt or 0,
                completion=completion or 0, remaining=max(0, limit-used-reserved))


def acknowledge(db,body):
    check(isinstance(body,dict) and set(body)=={"room","jobs"} and identifier(body["room"]))
    jobs = body["jobs"]
    check(isinstance(jobs,list) and 0<len(jobs)<=64 and all(type(x) is int and 0<x<2**53 for x in jobs)
          and len(set(jobs))==len(jobs))
    slots = ",".join("?" for _ in jobs)
    valid = db.execute(f"""SELECT count(*) FROM dialogue_work w JOIN dialogue_turns t ON w.turn=t.id
        WHERE t.room=? AND w.status='answered' AND w.job IN ({slots})""",(body["room"],*jobs)).fetchone()
    check(valid[0]==len(jobs))
    db.execute(f"DELETE FROM dialogue_unread WHERE job IN ({slots})", jobs)
    return dict(version=1,actionAllowed=False,room=body["room"],jobs=jobs)


def replies(db, turn):
    rows = db.execute("""SELECT w.job,actor,status,profile,model,result,finished,u.job
                         FROM dialogue_work w LEFT JOIN dialogue_unread u ON u.job=w.job
                         WHERE turn=? ORDER BY w.job""", (turn,))
    return [dict(job=job, actor=actor, name=loads(profile)["name"], state=status, model=model,
                 at=at, **({"unread":True} if unread else {}), **(loads(result) if result else {}))
            for job, actor, status, profile, model, result, at, unread in rows]


def prior_purchase(db, room, number, mode, quote, text):
    # Never use an answer as an input to the calculation. Only the owner's
    # immediately preceding question in this direct, non-withdrawn thread.
    if number<2 or mode!="ask" or quote or "再买" not in text:
        return None
    from .room_context import excluded
    if number-1 in excluded(db,room):
        return None
    row = db.execute("""SELECT t.text FROM dialogue_turns t JOIN dialogue_rooms r ON r.id=t.room
                        WHERE r.id=? AND r.kind='direct' AND t.turn=? AND t.mode='ask' AND t.quote IS NULL
                        AND EXISTS(SELECT 1 FROM dialogue_work w WHERE w.turn=t.id AND w.status='answered')""",
                     (room,number-1)).fetchone()
    return row[0] if row else None


def turns(db, room, *, before=None, count=PAGE, include_marks=True):
    rows = db.execute("""SELECT id,turn,at,mode,text,quote,record FROM dialogue_turns
        WHERE room=? AND turn<? ORDER BY turn DESC LIMIT ?""", (room, before or 2**53, count))
    result = []
    for key, n, at, mode, text, quote, record in rows:
        work = replies(db,key)
        follow_up(text, work)
        previous = prior_purchase(db,room,n,mode,quote,text)
        for item in work:
            if item["state"] == "answered":
                conflicts = contradictions(text,item["text"])
                # The lead may compare several alternatives. Only the explicit
                # final allocation can be checked as one set of line items.
                check_result = cross_check(text, item["text"], previous=previous,
                                           synthesis=mode in ("brief","roundtrip") and item is work[-1])
                if not check_result or check_result.get("scope")!="balance":
                    conflicts.extend(discrepancies(item["text"]))
                if conflicts:
                    item["conflicts"] = conflicts
                if check_result:
                    if conflicts:
                        check_result.pop("proposal",None)
                    item["totals"] = check_result
                elif baseline := purchase(text,previous):
                    # The answer may be too ambiguous to score. Still let the
                    # owner see the exact calculation, without claiming agreement.
                    item["calculation"] = baseline.calculation()
        result.append(dict(id=key, turn=n, at=at, mode=mode, text=text, quote=loads(quote) if quote else None,
                           record=record, replies=work))
    if result and include_marks:
        from .room_transfers import annotate
        annotate(db, room, result)
        visible = {item["id"]:item for item in result}
        slots = ",".join("?" for key in visible)
        for key, actor, version, saved, rating in db.execute(
                f"SELECT turn,actor,version,saved,rating FROM dialogue_marks WHERE turn IN ({slots})", tuple(visible)):
            visible[key].setdefault("marks",{})[actor] = dict(version=version,saved=bool(saved),rating=rating)
        if result[-1]["turn"] == 1:
            parent = db.execute("""SELECT t.room,t.turn,o.actor FROM dialogue_origins o
                JOIN dialogue_turns t ON o.source=t.id WHERE o.room=?""", (room,)).fetchone()
            if parent:
                result[-1]["origin"] = dict(room=parent[0], turn=parent[1], actor=parent[2])
    return result[::-1]


def room_lead(db,room,people):
    row = db.execute("""SELECT json_extract(data,'$.person') FROM dialogue_board
        WHERE room=? AND subject='lead' ORDER BY n DESC LIMIT 1""",(room,)).fetchone()
    return row[0] if row else people[0]


def listing(db):
    # Index reads never load full conversations. A job only belongs to its original turn.
    groups = dict(db.execute("SELECT room,group_key FROM dialogue_groups"))
    unseen = {r:(count,first) for r,count,first in db.execute("""SELECT t.room,count(*),min(t.turn)
        FROM dialogue_unread u JOIN dialogue_work w ON w.job=u.job JOIN dialogue_turns t ON t.id=w.turn
        WHERE w.status='answered' GROUP BY t.room""")}
    rows = db.execute("""SELECT r.id,r.kind,r.title,r.people,r.revision,r.updated,t.id,
        t.text,t.mode,t.record,f.text,l.goal,p.version,p.alias,p.pinned,p.archived,o.room,
        CASE WHEN r.kind='swarm' AND f.mode='note' AND NOT EXISTS(
          SELECT 1 FROM dialogue_turns q WHERE q.room=r.id AND q.mode='brief') THEN f.text END,
        (SELECT max(n) FROM dialogue_board WHERE room=r.id),
        (SELECT count(*) FROM dialogue_board b WHERE b.room=r.id AND json_extract(b.data,'$.done')=0
         AND NOT EXISTS(SELECT 1 FROM dialogue_board c WHERE c.room=b.room AND c.subject=b.subject AND c.n>b.n))
        FROM dialogue_rooms r
        LEFT JOIN dialogue_links l ON l.room=r.id
        LEFT JOIN dialogue_origins o ON o.room=r.id
        LEFT JOIN dialogue_labels p ON p.room=r.id
        LEFT JOIN dialogue_turns t ON t.room=r.id AND t.turn=r.revision
        LEFT JOIN dialogue_turns f ON f.room=r.id AND f.turn=1 ORDER BY r.updated DESC, r.rowid DESC""")
    for (room,kind,title,people,rev,updated,key,text,mode,record,first,goal,
         version,alias,pinned,archived,branch,plan,board,open_tasks) in rows:
        check((not rev and (kind == "group" or goal)) or (key is not None and first is not None))
        work = replies(db, key) if key else []
        last = next((item for item in reversed(work) if item["state"] == "answered"), None)
        members = loads(people)
        unread,start = unseen.get(room,(0,None))
        yield dict(id=room, kind=kind, title=title, people=members, revision=rev,
                   **({"branch":True} if branch else {}),
                   **({"groupKey":groups[room]} if room in groups else {}),
                   lead=room_lead(db,room,members) if board and len(members)>1 else members[0],
                   boardVersion=board or 0, todoCount=open_tasks,unread=unread,firstUnread=start,
                   updated=updated, latest=key or "", mode=mode or "new", topic=(first or title)[:90],
                   goal=goal, plan=plan, labelVersion=version or 0, alias=alias or "", pinned=bool(pinned), archived=bool(archived),
                   preview=(last["text"] if last else (record or text or
                            ("工单讨论 · 还没有发言" if goal else "群聊已建立，还没有发言")))[:120],
                   by=last["name"] if last else None,
                   jobs=[dict(actor=r["actor"], state=r["state"]) for r in work])


def organize(db, body):
    """Private, reversible labels never change a participant list, prompt, turn id or evidence."""
    check(isinstance(body,dict) and set(body)=={"room","revision","labelVersion","alias","pinned","archived"})
    room,alias = body["room"],body["alias"]
    check(identifier(room) and all(type(body[k]) is int and 0 <= body[k] < 2**53 for k in ("revision","labelVersion")))
    check(type(body["pinned"]) is bool and type(body["archived"]) is bool and not (body["pinned"] and body["archived"]))
    check(isinstance(alias,str) and alias.strip()==alias and len(alias)<=56 and
          all(c.isprintable() for c in alias),"请用一行、至多 56 字的名称。")
    item = db.execute("SELECT revision FROM dialogue_rooms WHERE id=?", (room,)).fetchone()
    check(item and item[0]==body["revision"], "有新消息，请先查看后再整理。")
    current = db.execute("SELECT version,alias,pinned,archived FROM dialogue_labels WHERE room=?", (room,)).fetchone()
    version,*before = current or (0,"",0,0)
    after = [alias,body["pinned"],body["archived"]]
    if before == after:
        return
    check(version==body["labelVersion"],"话题设置已有变化，请重新核对。")
    if body["archived"]:
        check(not db.execute("""SELECT 1 FROM dialogue_work w JOIN dialogue_turns t ON w.turn=t.id
            WHERE t.room=? AND w.status IN ('queued','running') LIMIT 1""",(room,)).fetchone(),
            "请等本轮结束后再归档。")
    db.execute("""INSERT INTO dialogue_labels VALUES(?,?,?,?,?) ON CONFLICT(room)
        DO UPDATE SET version=excluded.version,alias=excluded.alias,pinned=excluded.pinned,archived=excluded.archived""",
        (room,version+1,*after))


def search(db, body):
    """Search this owner partition only. A page is ordered by immutable turn rowids."""
    check(isinstance(body,dict) and {"query"} <= set(body) <= {"query","room","before"})
    term = body["query"]
    check(isinstance(term, str) and term.strip() and len(term) <= 96 and "\0" not in term,
          "请输入 1 到 96 个字。")
    room, before = body.get("room"), body.get("before", 2**53-1)
    check(room is None or identifier(room))
    check(type(before) is int and 0 < before < 2**53)
    key = "".join(term.lower().split())

    def match(value):
        return key in "".join(value.lower().split()) if value else False

    db.create_function("contains_words",1,match,deterministic=True)
    rows = db.execute("""SELECT t.rowid,t.room,t.turn,t.at,t.text,t.record,t.id FROM dialogue_turns t
        WHERE t.rowid<? AND (? IS NULL OR t.room=?) AND (contains_words(t.text) OR contains_words(t.record)
            OR EXISTS(SELECT 1 FROM dialogue_work w WHERE t.id=w.turn AND w.status='answered'
                AND contains_words(json_extract(w.result,'$.text'))))
        ORDER BY t.rowid DESC LIMIT 17""", (before,room,room)).fetchall()
    found = []
    for _, rid, number, at, text, record, tid in rows[:16]:
        source = [("我",text),("本机记录",record)]
        if not (match(text) or match(record)):
            source.extend((r["name"],r["text"]) for r in replies(db,tid) if r["state"] == "answered")
        name, value = next((n,v) for n,v in source if match(v))
        shown = " ".join(value.split())
        start = max(0, shown.lower().find(term.lower().strip()) - 24)
        if not start and key not in "".join(shown[:140].lower().split()):
            shown = "".join(value.split())
            start = max(0, shown.lower().find(key)-24)
        excerpt = ("…" if start else "") + shown[start:start+140] + ("…" if len(shown)>start+140 else "")
        found.append(dict(room=rid,turn=number,at=at,author=name,excerpt=excerpt))
    return dict(version=1, actionAllowed=False, hits=found, next=rows[15][0] if len(rows)>16 else None)


def quotation(db, room, quote):
    if quote is None:
        return None
    check(isinstance(quote, dict) and set(quote) == {"turn", "actor"} and identifier(quote["turn"]))
    turn, actor = quote["turn"], quote["actor"]
    row = db.execute("SELECT text FROM dialogue_turns WHERE id=? AND room=?", (turn, room)).fetchone()
    check(row)
    if actor == "me":
        return dict(turn=turn, actor=actor, name="我", text=row[0])
    for item in replies(db, turn):
        if item["actor"] == actor and item["state"] == "answered":
            return dict(turn=turn, actor=actor, name=item["name"], text=item["text"])
    raise Conflict("这条引用不在当前话题内。")


def room_spec(people,kind,title):
    check(isinstance(people,list) and 1 <= len(people) <= MAX_PEOPLE and
          all(isinstance(mid,str) for mid in people) and len(set(people)) == len(people))
    check(kind in KINDS and (kind == "direct") == (len(people) == 1))
    check(isinstance(title,str) and title.strip() == title and len(title) <= 56
          and not any(ord(c) < 32 for c in title) and (kind == "direct" or title))


def create_group(db,body,profiles):
    """Save an explicit membership choice without a turn, inference or grant."""
    if isinstance(body,dict) and "groupKey" in body:
        from .roster import consultation_groups
        check(set(body)=={"groupKey","people"})
        team=next((t for t in consultation_groups() if t["groupKey"]==body["groupKey"]),None)
        check(team and team["people"]==body["people"],"职能群名单已变，请刷新后重新选择。")
        # Inside the caller's write transaction. Identical names in a custom
        # group never grant access here, even with exactly the same people.
        old=db.execute("""SELECT g.room,r.kind,r.people FROM dialogue_groups g
                          LEFT JOIN dialogue_rooms r ON r.id=g.room WHERE g.group_key=?""",(team["groupKey"],)).fetchone()
        if old:
            check(old[1:]==("group",encode(team["people"])),"原职能群的名单无法核实。")
            return
        room=str(uuid4())
        create_group(db,dict(room=room,title=team["title"],people=team["people"]),profiles)
        db.execute("INSERT INTO dialogue_groups VALUES(?,?)",(team["groupKey"],room))
        return
    check(isinstance(body,dict) and set(body) == {"room","title","people"} and identifier(body["room"]))
    room,title,people = body["room"],body["title"],body["people"]
    room_spec(people,"group",title)
    spec = ("group",title,encode(people))
    prior = db.execute("SELECT kind,title,people FROM dialogue_rooms WHERE id=?", (room,)).fetchone()
    if prior:
        check(prior == spec,"这个群聊已经存在，请重新核对。")
        return
    check(all(p in profiles and profiles[p]["status"] in ("active","candidate") for p in people),
          "有成员已停用，请重新选择。")
    db.execute("INSERT INTO dialogue_rooms VALUES(?,?,?,?,0,?)", (room,*spec,now()))


def work_room(db,goal,actor):
    """The link is a navigation aid only. Never mirror the task status or its files."""
    prior = db.execute("SELECT room FROM dialogue_links WHERE goal=? AND actor=?", (goal,actor)).fetchone()
    if prior:
        return prior[0]
    room = str(uuid4())
    db.execute("INSERT INTO dialogue_rooms VALUES(?,'direct','',?,0,?)", (room,encode([actor]),now()))
    db.execute("INSERT INTO dialogue_links VALUES(?,?,?)", (room,goal,actor))
    return room


def normalize(body):
    fields = {"requestId", "room", "kind", "title", "people", "revision", "mode", "text", "to", "quote"}
    check(isinstance(body, dict) and fields <= set(body) <= fields | {"connection","origin","planOnly","lead","document","lesson"})
    check(not ("document" in body and "lesson" in body),"每次只能选用一种参考资料。")
    check(identifier(body["requestId"]) and identifier(body["room"]))
    check(type(body["revision"]) is int and 0 <= body["revision"] < 2**53)
    people, kind, mode = body["people"], body["kind"], body["mode"]
    room_spec(people,kind,body["title"])
    check(mode in MODES)
    if "lead" in body:
        check(body["lead"] in people and (mode in ("brief","relay","each") or
              (mode=="ask" and len(people)>1 and body["to"]==body["lead"])))
    if mode=="brief" and kind=="group":
        targets=body["to"]
        check(body.get("lead") in people and type(targets) is list and 1<=len(targets)<=2
              and all(person in people and person!=body["lead"] for person in targets)
              and len(set(targets))==len(targets), "请核对本群负责人和本轮分工。")
    elif mode=="roundtrip":
        check(kind in ("group","swarm") and body["to"] in people and body["quote"] and
              body["revision"] and not ({"lead","lesson","document","origin","planOnly"} & set(body)),
              "请选择本群原作者和另一位成员。")
    elif mode=="named":
        targets=body["to"]
        check(kind in ("group","swarm") and isinstance(targets,list) and 2 <= len(targets) <= len(people)
              and all(mid in people for mid in targets) and len(set(targets))==len(targets),
              "请从话题中点名至少两位不同成员。")
    else:
        check((mode == "ask" and body["to"] in people) or (mode != "ask" and body["to"] is None))
    check(mode not in ("each", "relay") or kind == "group")
    check(mode != "brief" or kind in ("group","swarm"))
    check(mode != "lookup" or body["text"] in ("成员职责", "本机用量", "本次分工"))
    text = body["text"]
    check(isinstance(text, str) and text.strip() and "\0" not in text and len(text) <= 1200,
          "请写下 1 至 1200 字。")
    if "planOnly" in body:
        check(body["planOnly"] is True and kind=="swarm" and mode=="note" and not body["revision"]
              and body["quote"] is None and "connection" not in body and "origin" not in body)
    else:
        check(kind != "swarm" or body["revision"] or mode == "brief", "发起蜂群需要目标和实际分工。")
    return people, kind, mode


def _source(db, origin, recipient):
    """Only an explicit link back to the same speaker. No implicit transcript or work context."""
    check(isinstance(origin,dict) and set(origin)=={"room","turn","actor"})
    room,turn,actor = origin["room"],origin["turn"],origin["actor"]
    check(identifier(room) and type(turn) is int and 0 < turn < 2**53 and isinstance(actor,str))
    row = db.execute("""SELECT t.id,r.people FROM dialogue_turns t JOIN dialogue_rooms r ON t.room=r.id
        LEFT JOIN dialogue_links l ON r.id=l.room WHERE t.room=? AND t.turn=? AND l.room IS NULL""",
        (room,turn)).fetchone()
    check(row, "这条消息无法在当前空间另开话题。")
    quotation(db,room,dict(turn=row[0],actor=actor))
    check(recipient == (room_lead(db,room,loads(row[1])) if actor=="me" else actor),
          "原话题的成员安排有更新，请在原消息上重新选择。")
    return row[0], actor


def append(db, body, profiles, budget, describe, *, check_models=None):
    people, kind, mode = normalize(body)
    key, room, revision = body["requestId"], body["room"], body["revision"]
    binding = digest(body)
    prev = db.execute("SELECT binding FROM dialogue_turns WHERE id=?", (key,)).fetchone()
    check(not db.execute("SELECT 1 FROM dialogue_void WHERE id=?", (key,)).fetchone(),
          "原请求已核对为未送达。请检查草稿。")
    if prev:
        check(prev[0] == binding, "该请求已用于另一条消息。")
        return False
    check(all(p in profiles for p in people))
    if "lesson" in body:
        from .member_lessons import bind
        bind(db,body)
    if "document" in body:
        from .seat_documents import bind
        bind(db,body)
    if body.get("planOnly"):
        check(all(profiles[p]["status"] in ("active","candidate") for p in people),
              "有成员已停用，请重新选择。")
    title = body["title"]
    prior = db.execute("SELECT kind,title,people,revision FROM dialogue_rooms WHERE id=?", (room,)).fetchone()
    if prior:
        check(prior == (kind, title, encode(people), revision), "话题已更新，请先查看新消息。")
        check(not db.execute("SELECT 1 FROM dialogue_labels WHERE room=? AND archived=1",(room,)).fetchone(),
              "话题已经归档。请恢复后再继续。")
        check(not db.execute("""SELECT 1 FROM dialogue_work j JOIN dialogue_turns t ON j.turn=t.id
            WHERE t.room=? AND j.status IN ('running','queued')""", (room,)).fetchone(), "请等本轮结束，或先停止回复。")
    else:
        check(not revision)
    source = None
    if "origin" in body:
        check(not prior and kind=="direct" and mode in ("note","ask") and body["quote"] is None)
        source = _source(db,body["origin"],people[0])
    quote = quotation(db, room, body["quote"])
    order = people
    if mode in ("each","relay","brief") or "lead" in body:
        lead = room_lead(db,room,people)
        check(body.get("lead",people[0]) == lead, "负责人已变更，请核对本次分工再发送。")
        order = [lead] + [key for key in people if key != lead]
    targets = {"ask": [body["to"]], "named": body["to"], "each": order, "relay": order,
               "brief": order[1:] + order[:1]}.get(mode, [])
    if mode=="brief" and kind=="group":
        check(prior, "请先保存本群再分派。")
        targets = [*body["to"],lead]
    elif mode=="roundtrip":
        from .auto_handoffs import targets_for
        targets=targets_for(db,body,quote)
    if targets:
        # A delayed POST cannot spend a different grant. Identical requests
        # already in the journal still resolve above, including after restart.
        check(identifier(body.get("connection")) and body["connection"] == budget.get("revision"),
              "本机模型或额度已有变化，请核对后再发送。")
        check(all(profiles[p]["status"] in ("active", "candidate") for p in targets), "有成员已停用，请重新选择。")
        check(budget["model"], "尚未连接本机模型。文字仍在草稿中。")
        check(len(targets) <= budget["remaining"], "本机回复额度不足。本轮未派发。")
    # Freeze every selected model with the original jobs. No partial reservation
    # if even one participant has no compatible model in the current grant.
    selected={p:budget.get("routes",{}).get(p,{}).get("model",budget["model"]) for p in targets}
    check(all(selected.values()),"部分成员指定的模型未启用，请在成员档案或本机模型与用量中核对。")
    if selected and check_models:
        check_models(set(selected.values()))
    record = describe([profiles[p] for p in people], body["text"], budget) if mode == "lookup" else None
    at = now()
    db.execute("""INSERT INTO dialogue_rooms VALUES(?,?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,updated=excluded.updated""",
        (room, kind, title, encode(people), revision+1, at))
    db.execute("INSERT INTO dialogue_turns VALUES(?,?,?,?,?,?,?,?,?)",
               (key, room, revision+1, at, mode, body["text"], encode(quote) if quote else None, record, binding))
    if source:
        db.execute("INSERT INTO dialogue_origins VALUES(?,?,?)", (room,*source))
    for mid in targets:
        db.execute("""INSERT INTO dialogue_work(turn,actor,status,profile,model)
            VALUES(?,?,'queued',?,?)""", (key, mid, encode(profiles[mid]), selected[mid]))
    return bool(targets)

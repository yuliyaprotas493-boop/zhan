"""Read-only delivery evidence for existing, explicitly budgeted discussion jobs."""
from json import loads

from batch2_protocol import Refusal, digest
from .dialogue_store import check, identifier, now, quotation

_PAGE = 10
_SCAN = 40
_BROKEN = "转交依据与本话题不符，请重新核对原文。"


def _seal(request, actor, at, sources):
    return digest(["room-handoff-v1", request, actor, at, sources])


def receipt(req, history, bot):
    """Called immediately before generate. The caller persists this only with
    an engine-verified answer. IDs and digests never enter the model prompt."""
    required = [t for t in history if t.get("required")]
    if not required or not all(t.get("handoff") for t in required):
        return None
    actor = bot["id"]
    sources = [[t["handoff"], t["name"], t["text"]] for t in required]
    if not any(path[-1] not in ("me", actor) for path, _, _ in sources):
        return None
    # Mandatory sources follow all optional recent history, even when an
    # older extract or a preference is present. Compare the final prompt.
    try:
        payload = req["prompt"].split("<|im_start|>user\n", 1)[1].split("<|im_end|>", 1)[0]
        data = loads(payload)
        actual = data["前文"][-len(sources):]
        if data["你的角色"] != bot["name"] or actual != [
                {"署名":name, "正文":text} for _, name, text in sources]:
            return None
    except (IndexError, KeyError, TypeError, ValueError):
        return None
    request = digest(req)
    at = now()
    return dict(at=at, seal=_seal(request, actor, at, sources))


def _confirmed(work, sources, earliest):
    # A queued job, inferred sequence, or old 'answered' flag is insufficient.
    result, finished = work["result"], work["at"]
    proof = result.get("handoff")
    if work["state"] != "answered" or not isinstance(proof, dict):
        return None
    at, request = proof.get("at"), result.get("request")
    if (type(at) is not int or type(finished) is not int or not earliest <= at <= finished
            or type(request) is not str or len(request) != 64 or not result.get("text")):
        return None
    meter = result.get("contextMeter")
    if (not isinstance(meter, dict) or type(meter.get("required")) is not int
            or meter["required"] != len(sources)):
        return None
    prompt, completion, window = result.get("prompt"), result.get("completion"), meter.get("window")
    if (not all(type(v) is int and v>0 for v in (prompt, completion, window))
            or prompt+completion>window):
        return None
    if _seal(request, work["actor"], at, sources) == proof.get("seal"):
        return at
    return None


def _work(db, key):
    entries = []
    for job, actor, status, raw, at, result in db.execute("""SELECT job,actor,status,profile,finished,result
            FROM dialogue_work WHERE turn=? ORDER BY job""", (key,)):
        person = loads(raw)
        check(person["id"] == actor, _BROKEN)
        reply = loads(result) if result and status == "answered" else {}
        entries.append(dict(job=job, actor=actor, state=status, name=person["name"], at=at,
                            purpose=person["purpose"], result=reply))
    return entries


def _quote(db, room, number, raw):
    if not raw:
        return None
    source = loads(raw)
    key, actor = source["turn"], source["actor"]
    row = db.execute("SELECT turn FROM dialogue_turns WHERE room=? AND id=? AND turn<?",
                     (room, key, number)).fetchone()
    check(row and quotation(db, room, dict(turn=key, actor=actor)) == source, _BROKEN)
    if actor == "me":
        return dict(turn=row[0], key=key, actor=actor, name="我", text=source["text"], at=0)
    original = next((w for w in _work(db,key) if w["actor"]==actor and w["state"]=="answered"), None)
    check(original, _BROKEN)
    return dict(turn=row[0], key=key, actor=actor, name=source["name"],
                text=source["text"], at=original["at"])


def _round(db, room, row):
    key, number, at, mode, text, raw = row
    quoted = _quote(db, room, number, raw)
    jobs = _work(db, key)
    automatic = mode == "roundtrip"
    if automatic:
        check(quoted and len(jobs)==2 and quoted["actor"]==jobs[1]["actor"]
              and jobs[0]["actor"]!=jobs[1]["actor"] and quoted["actor"]!="me", _BROKEN)
    # Never recompute the order from today's lead, roster, or mutable names.
    respondents = []
    for index, job in enumerate(jobs):
        incoming = []
        if mode in ("relay","roundtrip") or mode == "brief" and index == len(jobs)-1:
            incoming = [dict(turn=number, key=key, actor=w["actor"], name=w["name"],
                             text=w["result"].get("text"), at=w["at"]) for w in jobs[:index]]
        if quoted:
            # A round trip includes the author's original words before the
            # other member's answer. Only cross-member inputs count as links.
            incoming.insert(0 if automatic else len(incoming), quoted)
        links, sources = [], []
        earliest, complete = at, True
        for src in incoming:
            ready = bool(src["text"] and type(src["at"]) is int)
            if ready:
                earliest = max(earliest, src["at"])
                sources.append([[room, key, src["key"], src["actor"]], src["name"], src["text"]])
            else:
                complete = False
            if src["actor"] not in ("me", job["actor"]):
                links.append(dict(turn=src["turn"], actor=src["actor"], name=src["name"],
                                  at=src["at"] if ready else None,
                                  preview=src["text"][:72] if ready else None,
                                  clipped=bool(ready and len(src["text"])>72)))
        received = _confirmed(job, sources, earliest) if complete and links else None
        result = job["result"]
        respondents.append(dict(actor=job["actor"], name=job["name"], state=job["state"], at=job["at"],
                                purpose=job["purpose"], assignment=result.get("assignment"), links=links,
                                received=received))
    if automatic:
        outward, back = respondents
        if outward["received"] is None:
            back["received"] = None
        elif back["received"] is not None:
            outward["links"][0]["returned"] = dict(turn=number, actor=back["actor"],
                received=back["received"], at=back["at"], quote=dict(turn=key,actor=outward["actor"]))
    return dict(id=key, turn=number, at=at, mode=mode, question=text[:80], clipped=len(text)>80, members=respondents)


def _exchange(db, room, number):
    row = db.execute("""SELECT id,turn,at,mode,text,quote FROM dialogue_turns
        WHERE room=? AND turn=?""", (room, number)).fetchone()
    check(row, _BROKEN)
    return _round(db, room, row)


def _returns(db, room, rows):
    """Find a later explicit quotation back to the author, even across pages.
    Both directions require their own complete prompt/answer evidence."""
    edges = {}
    for row in rows:
        if row["mode"]=="roundtrip":
            continue  # Its return must be the second job of this exact turn.
        for target in row["members"]:
            if target["received"] is not None:
                for link in target["links"]:
                    edges.setdefault((row["id"],target["actor"],link["actor"]), []).append(link)
    if not edges:
        return
    # At most one candidate per direction. An ordinary follow-up to the same
    # author, a group broadcast, or a reply with the same text is insufficient.
    ids = sorted({key for key, _, _ in edges})
    candidates = db.execute("""SELECT MAX(t.turn),json_extract(t.quote,'$.turn') AS origin,
            json_extract(t.quote,'$.actor') AS sender,w.actor
        FROM dialogue_turns t JOIN dialogue_work w ON w.turn=t.id
        WHERE t.room=? AND t.turn>? AND t.mode='ask' AND t.quote IS NOT NULL
          AND w.status='answered' AND json_extract(t.quote,'$.turn') IN (""" +
        ",".join("?" for _ in ids) + ") GROUP BY origin,sender,w.actor",
        (room, min(row["turn"] for row in rows), *ids))
    for number, key, sender, author in candidates:
        links = edges.get((key, sender, author))
        if not links:
            continue
        back = _exchange(db, room, number)
        if len(back["members"]) != 1:
            continue
        reply = back["members"][0]
        if reply["actor"] != author or reply["received"] is None:
            continue
        for link in links:
            link["returned"] = dict(turn=number, actor=author, received=reply["received"], at=reply["at"],
                                    quote=dict(turn=key, actor=sender))


def _draft(db, room, body, profiles):
    """Read only the requested complete reply. No draft, job or budget write."""
    spec = body["draft"]
    check(isinstance(spec,dict) and set(spec)=={"turn","actor","source","author"})
    number, sender, source, author = (spec[k] for k in ("turn","actor","source","author"))
    revision = body["revision"]
    check(all(type(v) is int and 0<v<2**53 for v in (source,number,revision)) and source<=number<=revision)
    people, version = db.execute("SELECT people,revision FROM dialogue_rooms WHERE id=?", (room,)).fetchone()
    roster = loads(people)
    check(version == revision and not db.execute(
        "SELECT 1 FROM dialogue_labels WHERE room=? AND archived=1", (room,)).fetchone(),
        "话题已有变化，请刷新后核对。")
    check(not db.execute("""SELECT 1 FROM dialogue_turns t JOIN dialogue_work w ON w.turn=t.id
        WHERE t.room=? AND w.status IN ('running','queued')""", (room,)).fetchone(),
        "请等本轮结束后再引用回复。")
    check(sender!=author and all(isinstance(p,str) and p in roster and
          profiles.get(p,{}).get("status") in ("active","candidate") for p in (sender,author)),
          "请先核对原作者和回复人是否可用。")
    row = _exchange(db, room, number)
    check(row["mode"]!="roundtrip", "本轮已安排一次自动回传。需要再讨论时，请重新选择原文。")
    target = next((p for p in row["members"] if p["actor"]==sender), None)
    check(target and target["received"] is not None, _BROKEN)
    link = next((l for l in target["links"] if l["turn"]==source and l["actor"]==author), None)
    check(link, _BROKEN)
    _returns(db, room, [row])
    check("returned" not in link, "已核对到回传，请刷新回执。")
    quote = quotation(db, room, dict(turn=row["id"], actor=sender))
    return dict(version=1, actionAllowed=False, room=room, revision=version, draft=spec, quote=quote,
                received=target["received"], at=target["at"])


def _member_turn(db, key, actor):
    row = db.execute("""SELECT r.id,r.people,t.id,t.turn,t.at,t.mode,t.text,t.quote
        FROM dialogue_turns t JOIN dialogue_rooms r ON r.id=t.room
        WHERE t.id=? AND r.kind IN ('group','swarm')
        AND NOT EXISTS(SELECT 1 FROM dialogue_links l WHERE l.room=r.id)
        AND (t.mode IN ('relay','brief') OR
             (t.mode IN ('ask','named','each','roundtrip') AND t.quote IS NOT NULL))""", (key,)).fetchone()
    if not row or actor not in (people := loads(row[1])):
        return {}
    room = row[0]
    event = _round(db, room, row[2:])
    # Verify the complete receipt first. Only then project this member's edges.
    targets = {}
    for p in event["members"]:
        check(p["actor"] in people and all(l["actor"] in people for l in p["links"]), _BROKEN)
        links = [{k:l[k] for k in ("turn","actor","name","at")} for l in p["links"]
                 if actor in (l["actor"], p["actor"])]
        if links:
            targets[p["actor"]] = dict(room=room, turn=event["turn"], started=event["at"], links=links,
                                       **{k:p[k] for k in ("actor","name","state","at","received")})
    return targets


def _member(service, actor, before):
    book = service.check()
    check(isinstance(actor,str) and actor in service.profiles())
    rows, cursor, turns = [], None, {}
    with book._db() as db:
        # Bound the primary-key scan *before* filtering. A sparse page can be
        # empty with a cursor. Keep all sources of the same recipient together.
        jobs = db.execute("""SELECT job,turn,actor FROM dialogue_work
            WHERE job<? ORDER BY job DESC LIMIT ?""", (before,_SCAN+1)).fetchall()
        for i,(job,key,target) in enumerate(jobs):
            if i == _SCAN or len(rows) == _PAGE:
                cursor = jobs[i-1][0]
                break
            if key not in turns:
                turns[key] = _member_turn(db, key, actor)
            if target in turns[key]:
                rows.append(dict(job=job, **turns[key][target]))
    if service.check() is not book or getattr(service.host, "personal_space", False) is not True:
        raise Refusal("DISCUSSION_GRANT_REVOKED")
    return dict(version=1, actionAllowed=False, actor=actor, rows=rows, next=cursor)


def handle(service, body):
    if getattr(service.host, "personal_space", False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    check(isinstance(body,dict))
    before = body.get("before",2**53-1)
    check(type(before) is int and 0 < before < 2**53)
    if "actor" in body:
        check(set(body) <= {"actor","before"})
        return _member(service, body["actor"], before)
    check((set(body) <= {"room","before"} or set(body)=={"room","revision","draft"})
          and identifier(body.get("room")))
    room = body["room"]
    book = service.check()
    profiles = service.profiles() if "draft" in body else None
    with book._db() as db:
        check(db.execute("""SELECT 1 FROM dialogue_rooms r WHERE r.id=? AND r.kind IN ('group','swarm')
            AND NOT EXISTS(SELECT 1 FROM dialogue_links l WHERE l.room=r.id)""",(room,)).fetchone(),
              "请打开本机群聊或蜂群话题。")
        if "draft" in body:
            response = _draft(db, room, body, profiles)
        else:
            # Ordinary follow-ups to the original author and private notes are not
            # member transfers. Explicit quotations to multiple others count per recipient.
            rows = db.execute("""SELECT id,turn,at,mode,text,quote FROM dialogue_turns t
                WHERE room=? AND turn<? AND (mode IN ('relay','brief') OR
                  (mode IN ('ask','named','each','roundtrip') AND quote IS NOT NULL AND json_extract(quote,'$.actor')!='me'
                   AND EXISTS (SELECT 1 FROM dialogue_work w WHERE w.turn=t.id
                               AND w.actor!=json_extract(t.quote,'$.actor'))))
                ORDER BY turn DESC LIMIT ?""", (room, before, _PAGE+1)).fetchall()
            result = [_round(db, room, row) for row in rows[:_PAGE]]
            _returns(db, room, result)
            response = dict(version=1, actionAllowed=False, room=room, rows=result,
                            next=rows[_PAGE-1][1] if len(rows)>_PAGE else None)
    if service.check() is not book or getattr(service.host, "personal_space", False) is not True:
        raise Refusal("DISCUSSION_GRANT_REVOKED")
    return response

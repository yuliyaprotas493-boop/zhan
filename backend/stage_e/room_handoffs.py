"""Read-only delivery evidence for existing, explicitly budgeted discussion jobs."""
from json import loads

from batch2_protocol import Refusal, digest
from .dialogue_store import check, identifier, now, quotation

_PAGE = 10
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
    if not isinstance(meter, dict) or meter.get("required") != len(sources):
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
    # Never recompute the order from today's lead, roster, or mutable names.
    respondents = []
    for index, job in enumerate(jobs):
        incoming = []
        if mode == "relay" or mode == "brief" and index == len(jobs)-1:
            incoming = [dict(turn=number, key=key, actor=w["actor"], name=w["name"],
                             text=w["result"].get("text"), at=w["at"]) for w in jobs[:index]]
        if quoted:
            incoming.append(quoted)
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
    return dict(turn=number, at=at, mode=mode, question=text[:80], clipped=len(text)>80, members=respondents)


def handle(service, body):
    if getattr(service.host, "personal_space", False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    check(isinstance(body,dict) and set(body) <= {"room","before"} and identifier(body.get("room")))
    room, before = body["room"], body.get("before",2**53-1)
    check(type(before) is int and 0 < before < 2**53)
    with service.check()._db() as db:
        check(db.execute("""SELECT 1 FROM dialogue_rooms r WHERE r.id=? AND r.kind IN ('group','swarm')
            AND NOT EXISTS(SELECT 1 FROM dialogue_links l WHERE l.room=r.id)""",(room,)).fetchone(),
              "请打开本机群聊或蜂群话题。")
        # Ordinary follow-ups to the original author and private notes are not
        # member transfers. Explicit quotations to multiple others count per recipient.
        rows = db.execute("""SELECT id,turn,at,mode,text,quote FROM dialogue_turns t
            WHERE room=? AND turn<? AND (mode IN ('relay','brief') OR
              (mode IN ('ask','named','each') AND quote IS NOT NULL AND json_extract(quote,'$.actor')!='me'
               AND EXISTS (SELECT 1 FROM dialogue_work w WHERE w.turn=t.id
                           AND w.actor!=json_extract(t.quote,'$.actor'))))
            ORDER BY turn DESC LIMIT ?""", (room, before, _PAGE+1)).fetchall()
        result = [_round(db, room, row) for row in rows[:_PAGE]]
        service.check()
    service.check()
    return dict(version=1, actionAllowed=False, room=room, rows=result,
                next=rows[_PAGE-1][1] if len(rows)>_PAGE else None)

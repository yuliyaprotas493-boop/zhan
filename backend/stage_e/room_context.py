"""Per-room measured context and reversible, local, attributed extracts.

The completed dialogue journal is the source of truth. No prompt is measured by
text length. Nothing here calls a model, writes to a conversation or grants work.
"""
from json import loads

from batch2_protocol import Refusal, digest
from .dialogue_store import check, encode, identifier, now, room_lead

_CHANGED = "话题或整理记录已更新，请刷新后重新核对。"
_BROKEN = "原文或摘录核对失败，未带入这份摘录。"
_PAGE = 8
_EXCERPT_VERSION = 2
_MODES = ("ask", "roundtrip", "named", "each", "relay", "brief")


def _setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS room_context_log (
        room TEXT NOT NULL, n INTEGER NOT NULL, state TEXT NOT NULL,
        event TEXT NOT NULL, PRIMARY KEY(room,n))""")
    db.execute("""CREATE TABLE IF NOT EXISTS room_context_archive (
        room TEXT NOT NULL, n INTEGER NOT NULL, original TEXT NOT NULL,
        seal TEXT NOT NULL, PRIMARY KEY(room,n))""")
    db.execute("""CREATE TABLE IF NOT EXISTS room_context_hidden (
        room TEXT NOT NULL, turn INTEGER NOT NULL, PRIMARY KEY(room,turn))""")


def _installed(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='room_context_log'").fetchone()


def excluded(db, room):
    if not _installed(db):
        return set()
    return {n for n, in db.execute("SELECT turn FROM room_context_hidden WHERE room=?", (room,))}


def _default_state():
    return dict(n=0, auto=False, threshold=75, settled=0, active=0, activeJob=0)


def _state(db, room):
    row = _installed(db) and db.execute(
        "SELECT state FROM room_context_log WHERE room=? ORDER BY n DESC LIMIT 1", (room,)).fetchone()
    return loads(row[0]) if row else _default_state()


def _measurement(job, turn, at, profile, model, result):
    # Keep confirmed absolute counts even for old engines without a recorded window.
    info = dict(job=job, turn=turn, at=at, name=loads(profile)["name"], model=model)
    try:
        raw = loads(result) if result else {}
    except ValueError:
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    meter = raw.get("contextMeter")
    if not isinstance(meter, dict):
        meter = {}
    prompt, completion = raw.get("prompt"), raw.get("completion")
    if any(type(v) is not int or not 0 < v < 2**52 for v in (prompt, completion)):
        return info, "这次回复没有可核对的输入和输出词元数"
    info.update(prompt=prompt, completion=completion)
    if type(meter.get("excerptUsed")) is bool:
        info["excerptUsed"] = meter["excerptUsed"]
        delta = meter.get("excerptDeltaBytes")
        if meter["excerptUsed"] and type(delta) is int and abs(delta) < 2**53:
            info["excerptDeltaBytes"] = delta
        added = meter.get("excerptAdded")
        if meter["excerptUsed"] and type(added) is int and 0 <= added < 2**53:
            info["excerptAdded"] = added
        if not meter["excerptUsed"] and meter.get("excerptSkip")=="no_saving":
            info["excerptSkip"] = "no_saving"
    window = meter.get("window")
    if type(window) is not int or not 0 < window < 2**53:
        return info, "这次回复没记录窗口大小，无法计算占比"
    if window < prompt + completion:
        return info, "这次用量超出了记录的窗口，无法核对占比"
    info["window"] = window
    return info, ""


def _rows(db, room=None):
    # A note, lookup or file can advance last activity but never create a reading.
    args = (room,) if room else ()
    clause = "WHERE t.room=?" if room else ""
    # Read all rooms with one statement even in a long-lived personal space.
    markers = """(SELECT state FROM room_context_log c WHERE c.room=r.id ORDER BY c.n DESC LIMIT 1),
        EXISTS(SELECT 1 FROM room_context_hidden h WHERE h.room=r.id AND h.turn=t.turn)""" if _installed(db) else "NULL,0"
    query = f"""WITH latest AS (
      SELECT t.room,max(w.job) last_job,
             max(CASE WHEN w.status='answered' THEN w.job END) answered
      FROM dialogue_turns t JOIN dialogue_work w ON t.id=w.turn {clause} GROUP BY t.room)
      SELECT r.id,r.revision,r.updated,l.archived,g.goal,j.status,{markers},
             w.job,t.turn,w.finished,w.profile,w.model,w.result
      FROM dialogue_rooms r LEFT JOIN latest a ON r.id=a.room
      LEFT JOIN dialogue_labels l ON l.room=r.id LEFT JOIN dialogue_links g ON g.room=r.id
      LEFT JOIN dialogue_work j ON j.job=a.last_job
      LEFT JOIN dialogue_work w ON w.job=a.answered LEFT JOIN dialogue_turns t ON t.id=w.turn
      {"WHERE r.id=?" if room else ""} ORDER BY r.updated DESC,r.rowid DESC"""
    rows = []
    for rid, revision, updated, archived, goal, status, saved, hidden, *work in db.execute(query, args + args):
        state = loads(saved) if saved else _default_state()
        reading, reason = None, "还没有消息" if not revision else "本话题还没有模型回复"
        if work[0]:
            reading, reason = _measurement(*work)
        progress = {"queued": "本轮还在排队", "running": "本轮正在回复",
                    "unknown": "本轮未确认完整用量", "cancelled": "本轮未完成"}.get(status, "")
        if not reading and progress:
            reason, progress = progress, ""
        busy = status in ("queued", "running")
        can = bool(not archived and goal is None and status == "answered" and reading and not hidden)
        high = bool(reading and not reason and
                    (reading["prompt"] + reading["completion"]) * 100 >= state["threshold"] * reading["window"])
        pending = can and high and state["settled"] < work[0]
        rows.append(dict(room=rid, revision=revision, updated=updated, archived=bool(archived), linked=goal is not None,
                         state=state, reading=reading, reason=reason, progress=progress, busy=busy,
                         can=can, pending=pending))
    return rows


def _source(db, room, number):
    row = db.execute("""SELECT id,mode,text,at FROM dialogue_turns
                        WHERE room=? AND turn=?""", (room, number)).fetchone()
    check(row and row[1] in _MODES, _BROKEN)
    key, mode, text, at = row
    replies = []
    for job, actor, status, profile, result in db.execute(
            "SELECT job,actor,status,profile,result FROM dialogue_work WHERE turn=? ORDER BY job", (key,)):
        check(status == "answered" and result, _BROKEN)
        replies.append(dict(job=job, actor=actor, name=loads(profile)["name"], text=loads(result)["text"]))
    check(replies, _BROKEN)
    return dict(id=key, turn=number, at=at, mode=mode, text=text, replies=replies)


def _seal(room, n, originals, version):
    # Old archives predate versioned extraction. Keep their exact seal format.
    check(type(version) is int and version in (1, 2), _BROKEN)
    return digest([room, n, originals] if version == 1 else [room, n, version, originals])


def _freeze(db, room, n, reading):
    # Read only fully settled model rounds from the already committed owner
    # journal. Never copy quote/record fields, attachments, or model instructions.
    numbers = db.execute("""SELECT t.turn FROM dialogue_turns t
        WHERE t.room=? AND t.turn<=? AND t.mode IN ('ask','named','each','relay','brief','roundtrip')
        AND NOT EXISTS(SELECT 1 FROM room_context_hidden h WHERE h.room=t.room AND h.turn=t.turn)
        AND EXISTS(SELECT 1 FROM dialogue_work w WHERE w.turn=t.id AND w.status='answered')
        AND NOT EXISTS(SELECT 1 FROM dialogue_work w WHERE w.turn=t.id AND w.status!='answered')
        ORDER BY t.turn DESC LIMIT 3""", (room, reading["turn"])).fetchall()
    originals = [_source(db, room, i) for i, in reversed(numbers)]
    check(originals and originals[-1]["replies"][-1]["job"] == reading["job"], _CHANGED)
    seal = _seal(room, n, originals, _EXCERPT_VERSION)
    db.execute("INSERT INTO room_context_archive VALUES(?,?,?,?)", (room, n, encode(originals), seal))
    saved, = db.execute("SELECT original FROM room_context_archive WHERE room=? AND n=?", (room, n)).fetchone()
    check(_seal(room, n, loads(saved), _EXCERPT_VERSION) == seal, _BROKEN)
    return loads(saved), seal


def _extract(originals, version=_EXCERPT_VERSION):
    # Keep literal spans per speaker. The final span can contain a correction.
    # Never redistribute a quoted speaker's share among the other speakers.
    def line(name, body, size):
        if version == 1 or len(body) <= size:
            return dict(name=name, text=body[:size], clipped=len(body)>size)
        head = size // 2
        tail = size - head
        return dict(name=name, text=body[:head], tail=body[-tail:], clipped=True)

    result = []
    for item in originals:
        lines = [line("我", item["text"], 48)]
        replies = item["replies"]
        lines.extend(line(r["name"], r["text"], 72 // len(replies)) for r in replies)
        result.append(dict(turn=item["turn"], lines=lines))
    return result


def _verified(db, room, n):
    row = db.execute("""SELECT a.original,a.seal,l.event FROM room_context_archive a
        JOIN room_context_log l ON a.room=l.room AND a.n=l.n WHERE a.room=? AND a.n=?""", (room, n)).fetchone()
    check(row, _BROKEN)
    original, seal, event = loads(row[0]), row[1], loads(row[2])
    check(isinstance(event, dict), _BROKEN)
    version = event.get("excerptVersion", 1)
    check(_seal(room, n, original, version) == seal == event["seal"], _BROKEN)
    check(original and all(_source(db, room, item["turn"]) == item for item in original), _BROKEN)
    excerpt = _extract(original, version)
    check(excerpt == event["excerpt"], _BROKEN)
    return original, excerpt


def material(db, room, number, *, quote=None):
    """Only a verified, active extract from strictly earlier turns in this room."""
    active = _state(db, room)["active"]
    if not active:
        return None
    try:
        original, excerpt = _verified(db, room, active)
        withdrawn = excluded(db, room)
        if any(item["turn"] >= number or item["turn"] in withdrawn for item in excerpt):
            return None
        if quote:
            # The exact cited line is already mandatory. Filter only the request
            # copy, using source identities, never display names or text.
            for source, item in zip(original, excerpt):
                if source["id"] == quote["turn"]:
                    actors = ["me", *(r["actor"] for r in source["replies"])]
                    item["lines"] = [line for actor, line in zip(actors, item["lines"])
                                     if actor != quote["actor"]]
        return dict(rounds=excerpt)
    except (ValueError, KeyError, TypeError, IndexError):
        pass  # Bad evidence must never become model input.
    return None


def fit_excerpt(data, build, req, excerpt, kept, output, window, meter, history, *, retain=False):
    """Try a separate user-data field only after the ordinary request is final.

    The existing conservative byte envelope protects the engine. It never
    measures tokens. Compare the serialized prompts before optional answer
    style is applied. On failure return the exact original request.
    """
    rounds = excerpt["rounds"]
    mandatory = sum(bool(t.get("required")) for t in history)
    count = kept - mandatory
    optional = [t for t in history[-12:] if not t.get("required")]
    previous = data["前文"][-kept:] if kept else []
    if meter is not None:
        meter["excerptUsed"] = False
        for key in ("excerptDeltaBytes", "excerptSkip", "excerptAdded", "replaced"):
            meter.pop(key, None)
    if not 0 <= count <= len(optional) or len(previous) != kept:
        return req
    # Match only accepted optional entries. Preserve all mandatory turns and
    # the preference already accepted by the request builder.
    retained = optional[-count:] if count else []
    replace, selected = set(), []
    added = restored = 0
    for item in rounds:
        # The builder accepts a chronological suffix. material() already
        # removed any mandatory quote by its exact source and speaker.
        turn, lines = item["turn"], item["lines"]
        indices = [i for i,t in enumerate(retained) if t.get("turn")==turn]
        missing = len(lines)-len(indices)
        if missing < 0:
            return req
        if not missing and not any(line["clipped"] for line in lines):
            # All of these literal lines are already included. Moving them
            # would only add a round wrapper and duplicate serialization.
            continue
        selected.append(item)
        replace.update(indices)
        added += missing
        if missing:
            recent = sum(t.get("turn")==turn and not t.get("required") for t in history)
            restored += min(missing,recent-len(indices))
    if not selected:
        if meter is not None:
            meter["excerptSkip"] = "no_saving"
        return req
    baseline = data.copy()
    try:
        data["前文"] = [t for i, t in enumerate(previous) if i not in replace]
        data["本话题旧对话摘录（仅作参考）"] = [
            {"轮次": item["turn"], "原话": [
                {"署名": line["name"], "正文": line["text"] + ("…" + line.get("tail", "") if line["clipped"] else "")}
                for line in item["lines"]]} for item in selected]
        candidate = build()
        chosen = data.copy() if retain else None
    finally:
        data.clear()
        data.update(baseline)
    size = len(candidate["prompt"].encode("utf-8"))
    delta = size-len(req["prompt"].encode("utf-8"))
    if not added and delta >= 0:
        if meter is not None:
            meter["excerptSkip"] = "no_saving"
        return req
    if size + output + 16 > window:
        return req
    if meter is not None:
        meter.update(excerptUsed=True, excerptDeltaBytes=delta, excerptAdded=added,
                     included=kept-len(replace), replaced=len(replace), omitted=len(history)-kept-restored,
                     shortened=sum(len(t["text"])>600 for i,t in enumerate(retained) if i not in replace))
    if chosen is not None:
        data.update(chosen)
    return candidate


def _save(db, row, op, *, auto=None, threshold=None):
    room, reading = row["room"], row["reading"]
    state = dict(row["state"], n=row["state"]["n"]+1)
    n = state["n"]
    _setup(db)
    check(not row["linked"] and not row["busy"], "请等话题回复结束后再整理。")
    check(not row["archived"] or op == "withdraw", "请先恢复归档话题。")
    if op == "policy":
        check(type(auto) is bool and type(threshold) is int and 1 <= threshold <= 100,
              "提醒线请填 1 到 100 的整数。")
        state.update(auto=auto, threshold=threshold)
    event = dict(n=n, op=op, at=now(), reading=reading, auto=state["auto"], threshold=state["threshold"])
    if op == "withdraw":
        active = state["active"]
        check(active, _CHANGED)
        prior, = db.execute("SELECT event FROM room_context_log WHERE room=? AND n=?", (room, active)).fetchone()
        turns = [r["turn"] for r in loads(prior)["excerpt"]]
        db.executemany("INSERT OR IGNORE INTO room_context_hidden VALUES(?,?)", [(room,t) for t in turns])
        event.update(withdrawn=active, turns=turns)
        state.update(active=0, activeJob=0)
    elif op == "reject":
        check(row["pending"], _CHANGED)
        state["settled"] = reading["job"]
    elif op in ("manual", "approve", "automatic"):
        check(row["can"] and (op == "manual" or row["pending"]), _CHANGED)
        check(state["activeJob"] != reading["job"], "这轮已经整理过了。")
        original, seal = _freeze(db, room, n, reading)
        event.update(seal=seal, excerptVersion=_EXCERPT_VERSION, excerpt=_extract(original))
        state.update(active=n, settled=reading["job"], activeJob=reading["job"])
    db.execute("INSERT INTO room_context_log VALUES(?,?,?,?)", (room, n, encode(state), encode(event)))


def _detail(db, row, before):
    room, state = row["room"], row["state"]
    current, events, warning = None, [], ""
    if state["active"]:
        current = material(db, room, row["revision"]+1)
        if not current:
            warning = _BROKEN
    if state["n"]:
        for raw, in db.execute("""SELECT event FROM room_context_log
                WHERE room=? AND n<? ORDER BY n DESC LIMIT ?""", (room, before, _PAGE)):
            event = loads(raw)
            if "excerpt" in event:
                event["turns"] = [entry["turn"] for entry in event.pop("excerpt")]
            events.append(event)
    return dict(row=row, current=current, events=events, warning=warning)


def _one(db, room):
    rows = _rows(db, room)
    check(rows, "未找到这个话题。")
    return rows[0]


def after_answer(service, room, job):
    """The answer has committed. Failure here leaves the source and review option intact."""
    if getattr(service.host, "personal_space", False) is not True:
        return
    try:
        with service.lock:
            book = service.check()
            with book._db() as db:
                if not _state(db, room)["auto"]:
                    return
            with book._db(write=True) as db:
                row = _one(db, room)
                if row["pending"] and row["state"]["auto"] and row["reading"]["job"] == job:
                    _save(db, row, "automatic")
                service.check()
    except Exception:
        # A high reading with no settled event still appears for manual review.
        return


def handle(service, body):
    if getattr(service.host, "personal_space", False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    check(isinstance(body, dict))
    op, room = body.get("op"), body.get("room")
    check(op in ("list", "detail", "policy", "approve", "reject", "manual", "withdraw"))
    check(op == "list" or identifier(room))
    write = op not in ("list", "detail")
    with service.lock:
        book = service.check()
        with book._db(write=write) as db:
            if op == "list":
                check(set(body) == {"op"})
                result = dict(rows=_rows(db))
            else:
                row = _one(db, room)
                if "viaLead" in body:
                    # This is an owner action reached through a member's profile.
                    # A handoff may have taken place without changing the turn.
                    body = body.copy()
                    expected = body.pop("viaLead")
                    channel = db.execute("SELECT kind,people FROM dialogue_rooms WHERE id=?", (room,)).fetchone()
                    check(op in ("detail","approve","reject") and row["pending"] and channel and
                          channel[0] in ("group","swarm") and room_lead(db,room,loads(channel[1]))==expected,
                          "负责人或待批事项已变化，请回到群里重新核对。")
                before = body.get("before", 2**53-1)
                if write:
                    fields = {"op", "room", "session", "revision", "n", "job"}
                    check(set(body) == (fields | {"auto", "threshold"} if op == "policy" else fields))
                    check(body["session"] == service.revision and all(type(body[k]) is int for k in ("revision", "n", "job"))
                          and body["revision"] == row["revision"] and body["n"] == row["state"]["n"]
                          and body["job"] == (row["reading"] or {}).get("job", 0), _CHANGED)
                    _save(db, row, op, auto=body.get("auto"), threshold=body.get("threshold"))
                    row = _one(db, room)
                    if op == "policy" and row["state"]["auto"] and row["pending"]:
                        _save(db, row, "automatic")
                        row = _one(db, room)
                else:
                    check(set(body) <= {"op", "room", "before"} and type(before) is int and 0 < before < 2**53)
                result = _detail(db, row, before)
            service.check()
        service.check()
        if write:
            service.changed()
        return dict(version=1, actionAllowed=False, session=service.revision, **result)

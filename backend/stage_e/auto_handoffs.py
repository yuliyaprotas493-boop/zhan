"""One explicit, local round trip. Both reservations belong to one turn.

Dialogue still owns inference, grants, settlement and stopping. No worker,
retry, delayed POST, secondary journal or general-purpose delegation here.
"""
from json import loads

from batch2_protocol import digest
from .dialogue_store import check, encode
from .room_context import excluded
from .room_handoffs import _exchange, _quote

_FIELDS = {"requestId","room","kind","title","people","revision","mode","text","to","quote","connection"}
_INVALID = "请在同一话题引用一位成员的完整回复，点名另一位成员，再由原作者收尾。"


def targets_for(db, body, quote):
    """Invoked in append's write transaction before *either* model is reserved."""
    room, recipient, people = body["room"], body["to"], body["people"]
    check(set(body)==_FIELDS and body["mode"]=="roundtrip" and body["kind"] in ("group","swarm")
          and body["revision"] and quote and recipient in people and quote["actor"] in people
          and recipient != quote["actor"] and quote["actor"] != "me", _INVALID)
    check(not db.execute("SELECT 1 FROM dialogue_links WHERE room=?", (room,)).fetchone(), _INVALID)
    source = _quote(db, room, body["revision"]+1, encode(quote))
    check(source and type(source["at"]) is int and source["at"]>0 and source["text"]
          and source["turn"] not in excluded(db,room), _INVALID)
    return [recipient, quote["actor"]]


def may_start(service, db, key, room, person, *, running=False):
    """A stale grant or a broken dependency cancels just this turn before dispatch."""
    if (getattr(service.host,"personal_space",False) is not True or not service.model
            or service.interrupted.is_set() or service.stopping.is_set()):
        return False
    row = db.execute("""SELECT r.kind,r.title,r.people,t.turn,t.text,t.quote,t.binding
        FROM dialogue_turns t JOIN dialogue_rooms r ON r.id=t.room
        WHERE t.id=? AND t.room=? AND t.mode='roundtrip' AND t.turn=r.revision
        AND NOT EXISTS(SELECT 1 FROM dialogue_labels l WHERE l.room=r.id AND l.archived=1)""",
        (key,room)).fetchone()
    jobs = db.execute("""SELECT actor,profile,model,status FROM dialogue_work
        WHERE turn=? ORDER BY job""", (key,)).fetchall()
    if not row or len(jobs)!=2:
        return False
    profiles = service.profiles()
    try:
        kind, title, raw, number, text, saved, binding = row
        quote = loads(saved)
        # Reconstruct the owner's exact request, including the connection
        # revision. Changes to order, source or room cannot redirect a grant.
        body = dict(requestId=key,room=room,kind=kind,title=title,people=loads(raw),
                    revision=number-1,mode="roundtrip",text=text,to=jobs[0][0],
                    quote=dict(turn=quote["turn"],actor=quote["actor"]),connection=service.revision)
        if digest(body)!=binding or [j[0] for j in jobs]!=targets_for(db,body,quote):
            return False
        for actor, profile, model, _ in jobs:
            if (not model or model not in (service.model,service.allowed_alternate)
                    or profiles.get(actor)!=loads(profile) or profiles[actor]["status"] not in ("active","candidate")):
                return False
        first, last = jobs
        expected = "running" if running else "queued"
        if person["id"]==first[0]:
            return first[3]==expected and last[3]=="queued"
        if person["id"]!=last[0] or first[3]!="answered" or last[3]!=expected:
            return False
        # Use exactly the same input proof as the owner's receipt view. A
        # completed flag or an unverified reply never unlocks the second job.
        outward = _exchange(db,room,number)["members"][0]
        return outward["received"] is not None
    except (ValueError,KeyError,IndexError,TypeError):
        return False


def complete_context(room, item, profile, history):
    """The question stays owner-authored. Only mandatory quoted data is added."""
    first, last = item["replies"]
    check(item["quote"]["actor"]==last["actor"] and first["actor"]!=last["actor"]
          and history and history[-1].get("required"), _INVALID)
    if profile["id"]==first["actor"]:
        return "请核对前文最后一条引用，针对本次提问给出具体意见，供原作者参考。"
    check(profile["id"]==last["actor"] and first["state"]=="answered" and first.get("text"), _INVALID)
    history.append(dict(name=first["name"],text=first["text"],required=True,
                        handoff=[room,item["id"],item["id"],first["actor"]]))
    return "前文最后两条依次是你的原话、另一位成员的回复。请核对两条意见，按用户本次提问给出最终建议。"

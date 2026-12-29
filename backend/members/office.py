"""Owner-directed tenure changes. Runs inside the existing C registry, not a model route."""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
import unicodedata

from .common import MemberError, _json, _now
from .constitution import CORE, OFFICE, read_charter

ACTOR = "organization.owner"
ACTIONS = ("appoint", "pause", "resume", "release", "move", "rename")


def _rename(db, mid, value, now):
    name = unicodedata.normalize("NFKC", value).strip()
    if (not re.fullmatch(r"[\w· -]{1,24}", name) or not any(c.isalnum() for c in name)
            or db.execute("SELECT 1 FROM members WHERE display_name=? COLLATE NOCASE", (name,)).fetchone()):
        raise MemberError("choose a distinct public name")
    db.execute("UPDATE members SET display_name=?, updated_at=?, version=version+1 WHERE member_id=?",
               (name, now, mid))


def _digest(value):
    return sha256(_json(value).encode()).hexdigest()


def _snapshot(store, db, mid):
    charter = read_charter(db, store)
    seats = {s["id"]: {"id": s["id"], "name": s["name"]} for s in charter["seats"]}
    if not any(s["founder"] == mid for s in charter["seats"]):
        return None
    member = db.execute("SELECT status,version FROM members WHERE member_id=?", (mid,)).fetchone()
    rows = db.execute("""SELECT * FROM assignments WHERE status IN ('active','paused')
        AND (project_id=? OR member_id=?) ORDER BY assignment_id""", (OFFICE, mid)).fetchall()
    mine = [r for r in rows if r["member_id"] == mid]
    # Never pause someone with other authorities or revive work outside this mandate.
    governed = not mine or (len(mine) == 1 and mine[0]["project_id"] == OFFICE
                and mine[0]["seat_id"] in CORE and mine[0]["status"] == "active"
                and not mine[0]["goal_ref"] and not mine[0]["unit_ref"]
                and json.loads(mine[0]["scope_json"]) == ["read"])
    current = mine[0] if mine and governed else None
    occupied = {r["seat_id"] for r in rows}
    enabled = {r[0] for r in db.execute("SELECT seat_id FROM seats WHERE status='active'")}
    choices = [s for sid, s in seats.items() if sid in enabled and sid not in occupied]
    status = member["status"]
    actions = []
    if governed and status in ("candidate", "active", "paused"):
        if current:
            actions = ["resume" if status == "paused" else "pause", "release"]
            if status == "active" and choices:
                actions.append("move")
        elif status == "paused":
            actions = ["resume"]
        elif choices:
            actions = ["appoint"]
    if governed and status != "retired":
        actions.append("rename")
    events = db.execute("""SELECT event_id,at,detail_json FROM member_events WHERE member_id=?
        AND actor_ref=? AND event_type='office_change' ORDER BY rowid DESC LIMIT 30""", (mid, ACTOR)).fetchall()
    history = []
    for event in events:
        detail = json.loads(event["detail_json"])
        history.append(dict(at=datetime.fromtimestamp(event["at"], timezone.utc).isoformat(),
                            action=detail["action"], seat=seats.get(detail["seat"]),
                            previous=seats.get(detail["previous"])))
    version = _digest([mid, member["version"], [r["assignment_id"] for r in rows],
                       events[0]["event_id"] if events else None, actions, choices])
    return (dict(version=version, current=seats[current["seat_id"]] if current else None,
                 actions=actions, choices=choices, history=history, status=status), current)


def office(store, mid):
    with closing(store._connect()) as db, db:
        db.execute("BEGIN")
        result = _snapshot(store, db, mid)
        return result[0] if result else None


def change_office(store, mid, command, *, authorize):
    action = command.get("action")
    designate = action in ("appoint", "move")
    keys = {"action", "version", "requestId"} | ({"seatId"} if designate else set())
    if action == "rename":
        keys.add("name")
    if (set(command) != keys or not all(isinstance(v, str) for v in command.values())
            or not re.fullmatch("[a-zA-Z0-9._:-]{1,128}", command["requestId"])):
        raise MemberError("invalid mandate")
    source = "owner." + _digest(command["requestId"])
    fingerprint = _digest([mid, command])
    with closing(store._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if authorize() is not True:
            raise MemberError('owner grant required')
        prior = db.execute("""SELECT detail_json FROM member_events WHERE actor_ref=?
                    AND event_type='office_change' AND source_ref=?""", (ACTOR, source)).fetchone()
        if prior:
            if json.loads(prior[0])["fingerprint"] != fingerprint:
                raise MemberError("request already used")
            return dict(applied=True, replay=True)
        snapshot = _snapshot(store, db, mid)
        if snapshot is None:
            raise MemberError("not a founding member")
        view, old = snapshot
        if view["version"] != command["version"] or action not in view["actions"]:
            raise MemberError("stale or unavailable mandate")
        before = old["seat_id"] if old else None
        sid = command.get("seatId", before)
        if designate and sid not in {s["id"] for s in view["choices"]}:
            raise MemberError("seat unavailable")
        now = _now()
        aid = old["assignment_id"] if old else None
        if action == "rename":
            _rename(db, mid, command["name"], now)
        if action in ("move", "release"):
            store._close_assignment(db, aid, "ended", now)
        if action in ("pause", "resume") or (action == "appoint" and view["status"] == "candidate"):
            store._set_status(db, mid, "paused" if action == "pause" else "active", ACTOR, source, now)
        if designate:
            aid = store._new_assignment(db, mid, OFFICE, None, None, source, ["read"], sid, aid, now)
        store._event(db, mid, "office_change", ACTOR, source, now,
                     dict(action=action, seat=sid, previous=before, assignment_id=aid, fingerprint=fingerprint))
        if authorize() is not True:
            raise MemberError('owner grant required')
    return dict(applied=True, replay=False)

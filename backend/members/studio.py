"""One-time, owner-authorized read-only offices in the existing member registry."""
from contextlib import closing

from .common import MemberError, _json, _json_read, _now
from .constitution import FUNCTIONS, KEY, OFFICE, read_charter
from .office import ACTOR, _digest

_INIT = "studio.founding-offices.v1"


def _fresh(db, seats):
    # A restored organization may have seven candidates and no live terms.
    # Archive events and even ended terms are evidence that it is not pristine.
    if (db.execute("SELECT 1 FROM assignments WHERE project_id=? LIMIT 1", (OFFICE,)).fetchone()
            or db.execute("""SELECT 1 FROM member_events WHERE event_type IN
                          ('office_change','archive_imported','archive_closed') LIMIT 1""").fetchone()):
        raise MemberError("existing governance or migrated organization")
    for seat in seats:
        sid, mid = seat["id"], seat["founder"]
        original = db.execute("""SELECT m.created_at FROM members m JOIN seats s ON s.seat_id=?
              WHERE m.member_id=? AND m.status='candidate' AND m.version=1 AND s.status='active'
              AND m.display_name=s.label AND m.purpose=s.purpose AND m.created_at=s.created_at
              AND m.updated_at=m.created_at AND m.profile_json=?
              AND NOT EXISTS(SELECT 1 FROM assignments WHERE member_id=m.member_id OR seat_id=s.seat_id)""",
              (sid, mid, _json(dict(foundingSeat=sid, capabilities=[])))).fetchone()
        events = db.execute("""SELECT event_type,actor_ref,source_ref,at FROM member_events
                             WHERE member_id=? LIMIT 2""", (mid,)).fetchall()
        if not original or len(events) != 1 or tuple(events[0]) != ("created", KEY, None, original[0]):
            raise MemberError("first appointment requires untouched founding seats")


def establish(store, *, authorize) -> None:
    """Never fill later vacancies. The marker records initialization, not current authority."""
    with closing(store._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not callable(authorize) or authorize() is not True:
            raise MemberError("owner grant required")
        seats = read_charter(db, store)["seats"]
        identity = _digest({seat["id"]: seat["founder"] for seat in seats})
        prior = db.execute("SELECT value FROM metadata WHERE key=?", (_INIT,)).fetchone()
        if prior:
            if prior[0] != identity:
                raise MemberError("founding mandate changed")
            return
        _fresh(db, seats)
        now = _now()
        for seat in seats:
            sid, mid = seat["id"], seat["founder"]
            source = _INIT + "." + sid
            store._set_status(db, mid, "active", ACTOR, source, now)
            aid = store._new_assignment(db, mid, OFFICE, None, None, source, ["read"], sid, None, now)
            store._event(db, mid, "office_change", ACTOR, source, now,
                         dict(action="appoint", seat=sid, previous=None, assignment_id=aid,
                              fingerprint=_digest([source, mid, sid])))
        if any(_holder(db, s["id"]) != s["founder"] for s in seats):
            raise MemberError("initial term is incomplete")
        db.execute("INSERT INTO metadata VALUES(?,?)", (_INIT, identity))
        if authorize() is not True:
            raise MemberError("owner grant required")


def _documented(db, term):
    """Both direct registry appointments and owner-directed changes are valid."""
    mid, sid, aid = term["member_id"], term["seat_id"], term["assignment_id"]
    predecessor = term["predecessor_id"]
    previous = None
    if predecessor:
        old = db.execute("""SELECT seat_id FROM assignments WHERE assignment_id=? AND member_id=?
                         AND project_id=? AND status='ended' AND ended_at=? AND scope_json=?""",
                         (predecessor, mid, OFFICE, term["created_at"], _json(["read"]))).fetchone()
        if not old:
            return False
        previous = old["seat_id"]
    matches = 0
    for kind, actor, detail in db.execute("""SELECT event_type,actor_ref,detail_json FROM member_events
            WHERE member_id=? AND source_ref=? AND at=?
            AND event_type IN ('office_change','appointed','seat_changed')""",
            (mid, term["authority_ref"], term["created_at"])):
        data = _json_read(detail, None)
        if not isinstance(data, dict):
            return False
        if kind == "office_change":
            matches += (actor == ACTOR and data.get("action") == ("move" if predecessor else "appoint")
                        and data.get("previous") == previous and data.get("seat") == sid
                        and data.get("assignment_id") == aid)
        elif kind == "appointed":
            matches += (predecessor is None and data.get("project_id") == OFFICE
                        and data.get("seat_id") == sid and data.get("assignment_id") == aid)
        elif kind == "seat_changed":
            matches += (predecessor is not None and data.get("from_assignment") == predecessor
                        and data.get("from_seat") == previous and data.get("to_assignment") == aid
                        and data.get("to_seat") == sid)
    return matches == 1


def _holder(db, sid, *, details=False):
    terms = db.execute("""SELECT a.*,m.status AS member_state,m.member_kind
          FROM assignments a LEFT JOIN members m USING(member_id)
          WHERE a.seat_id=? AND a.status IN ('active','paused') LIMIT 2""", (sid,)).fetchall()
    if len(terms) != 1:
        return None
    term = terms[0]
    if (term["member_state"] == "active" and term["member_kind"] == "formal"
            and term["project_id"] == OFFICE and term["status"] == "active"
            and term["goal_ref"] is None and term["unit_ref"] is None
            and term["started_at"] == term["created_at"] and term["ended_at"] is None
            and term["authority_ref"] not in ("", "archived")
            and term["scope_json"] == _json(["read"]) and _documented(db, term)):
        return term if details else term["member_id"]


def team(store, *, include_terms=False, founding_only=False) -> dict:
    """Read effective appointments. A first-use consent may require the founding terms."""
    with closing(store._connect()) as db, db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        seats = read_charter(db, store)["seats"]
        result = {}
        for (key, role, duty), seat in zip(FUNCTIONS, seats, strict=True):
            sid, name = seat["id"], seat["incumbent"]
            term = _holder(db, sid, details=True) if name else None
            holder = term["member_id"] if term else None
            if founding_only and (not term or holder != seat["founder"]
                                  or term["authority_ref"] != _INIT + "." + sid
                                  or term["predecessor_id"] is not None):
                raise MemberError("founding term changed")
            result[key] = dict(seat=sid, role=role, duty=duty, available=bool(holder),
                               holder=holder, name=name if holder else None)
            if include_terms and term:
                result[key].update(term=term["assignment_id"], startedMs=int(term["started_at"]*1000))
        return result

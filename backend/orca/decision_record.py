"""Private append-only observations. Only trusted adapters supply identity,
source, timestamp and authorized evidence. Never use a record as a grant.
"""
from contextlib import closing, contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
import stat


def _text(value):
    if type(value) is not str or not value.strip() or len(value) > 1024:
        raise ValueError("invalid decision field")
    return value


def _time(value):
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError("invalid decision time")
    return value


def _strings(values):
    if type(values) not in (tuple, list) or len(values) > 256:
        raise ValueError("invalid decision list")
    return [_text(v) for v in values]


def _json(data):
    result = json.dumps(data, ensure_ascii=False, allow_nan=False,
                        sort_keys=True, separators=(',', ':'))
    if len(result.encode()) > 65536:
        raise ValueError("decision exceeds record limit")
    return result


def _digest(*values):
    return hashlib.sha256(_json(values).encode()).hexdigest()


def group_ids(request, document=None, family=None):
    fields = (("request", request), ("document", document), ("family", family))
    return tuple(_digest(name, _text(value)) for name, value in fields if value is not None)


def verified_groups(values, known):
    # Advice-only decisions have no goal. Their sealed group hashes still
    # constrain the split after an interruption or a withdrawn answer.
    if (type(values) is not list or len(values) != 3
            or any(type(v) is not str or len(v) != 64 for v in values)
            or tuple(values[:len(known)]) != known):
        raise ValueError("decision groups changed")
    return tuple(values)


def _partition(db, subject, project):
    ledger = Path(db).resolve()
    owner = _digest(str(ledger), _text(subject), _text(project))
    return ledger.parent / '.decisions' / (owner + '.sqlite'), owner


def _identity(db, subject, project, request_id, version):
    path, owner = _partition(db, subject, project)
    return path, _digest(owner, _text(request_id), _text(version))


@contextmanager
def _open(path, *, create=False, write=False, timeout=5.0):
    if create:
        path.parent.mkdir(mode=0o700, exist_ok=True)
    directory = path.parent.lstat()
    if not stat.S_ISDIR(directory.st_mode) or directory.st_mode & 0o077:
        raise ValueError("private decision directory required")
    if create:
        try:
            path.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            if path.is_symlink():
                raise ValueError("private decision file cannot be a link") from None
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_nlink != 1:
        raise ValueError("invalid private decision file")
    mode = 'rw' if write else 'ro'
    with closing(sqlite3.connect(path.as_uri() + '?mode=' + mode, uri=True, timeout=timeout)) as conn, conn:
        if write:
            conn.execute("BEGIN IMMEDIATE")
        if create:
            conn.execute("CREATE TABLE IF NOT EXISTS decisions("
                         "key TEXT PRIMARY KEY, body TEXT NOT NULL, sealed INTEGER NOT NULL)")
            conn.execute("CREATE TABLE IF NOT EXISTS events("
                         "event TEXT PRIMARY KEY, key TEXT NOT NULL, body TEXT NOT NULL,"
                         "known INTEGER NOT NULL)")
            conn.execute("CREATE INDEX IF NOT EXISTS by_decision ON events(key)")
        yield conn


def _safety(value):
    """The host supplies an attributed assessment, never model or client flags."""
    flags = ("critical", "mustEscalate", "escalated")
    if (type(value) is not dict or set(value) != {"source", "version", *flags}
            or not _text(value["source"]) or not _time(value["version"])
            or any(type(value[k]) is not bool for k in flags)):
        raise ValueError("invalid safety assessment")
    return value


def seal(db, *, subject, project, request_id, version, input_version, policy_version,
         samples, options, risks, recommendation, action_allowed, stop_reason,
         reopen, now, prediction=None, safety=None):
    """Persist once. A replay may advance the clock, never change the inputs."""
    path, key = _identity(db, subject, project, request_id, version)
    _time(now)
    choices = _strings(options)
    if (len(set(choices)) != len(choices) or type(action_allowed) is not bool
            or (recommendation is not None and recommendation not in choices)):
        raise ValueError("inconsistent decision")
    if type(samples) not in (tuple, list) or len(samples) > 256:
        raise ValueError("invalid evidence")
    refs = []
    for ref, rev in samples:
        if type(rev) is not int or rev < 1:
            raise ValueError("invalid evidence version")
        refs.append((_text(ref), rev))
    body = _json(dict(key=key, subject=subject, project=project, request_id=request_id,
                      version=version, input_version=_text(input_version),
                      policy_version=_text(policy_version), samples=refs, options=choices,
                      risks=_strings(risks), recommendation=recommendation,
                      action_allowed=action_allowed, stop_reason=_text(stop_reason),
                      reopen=_text(reopen), prediction=prediction,
                      **({"safety": _safety(safety)} if safety is not None else {})))
    with _open(path, create=True, write=True) as conn:
        row = conn.execute("SELECT body,sealed FROM decisions WHERE key=?", (key,)).fetchone()
        if row is None:
            conn.execute("INSERT INTO decisions VALUES(?,?,?)", (key, body, now))
        elif row[0] != body or now < row[1]:
            raise ValueError("decision replay conflict")
        else:
            now = row[1]
    return dict(json.loads(body), sealed_at=now)


def _exposed(conn, request_id, key):
    if (conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='advice_seen'").fetchone()
            and conn.execute("SELECT 1 FROM advice_seen WHERE request=?", (_digest(request_id),)).fetchone()):
        return True
    # Older private partitions did not label suggestions. A prior observation
    # for another room version cannot certify a blind choice on this request.
    return bool(conn.execute("""SELECT 1 FROM decisions WHERE key!=?
        AND json_extract(body,'$.version') LIKE 'rooms:%'
        AND json_extract(body,'$.request_id')=? LIMIT 1""", (key, request_id)).fetchone())


def advice_seen(db, *, subject, project, request_id, version, mark=False):
    """The partition identifies the owner/project. Mode and version never reset exposure."""
    path, key = _identity(db, subject, project, request_id, version)
    with _open(path, write=mark) as conn:
        if mark:
            if not conn.execute("SELECT 1 FROM decisions WHERE key=?", (key,)).fetchone():
                raise ValueError("unsealed advice")
            conn.execute("CREATE TABLE IF NOT EXISTS advice_seen(request TEXT PRIMARY KEY) STRICT")
            conn.execute("INSERT OR IGNORE INTO advice_seen VALUES(?)", (_digest(request_id),))
            return True
        return _exposed(conn, request_id, key)


def feedback(db, *, subject, project, request_id, version, event_id, source, choice,
             scope, now, shown=(), owner_binding=None):
    """Return True only on the first attributable choice, never on a retry."""
    if source != 'user' or choice is None:
        return False
    if scope not in ('once', 'project'):
        raise ValueError("invalid feedback scope")
    path, key = _identity(db, subject, project, request_id, version)
    event = dict(source=source, event_id=_text(event_id), choice=_text(choice),
                 scope=scope, shown=_strings(shown))
    if owner_binding is not None:
        event["owner_binding"] = _text(owner_binding)
    body = _json(event)
    try:
        with _open(path, write=True) as conn:
            row = conn.execute("SELECT body,sealed FROM decisions WHERE key=?", (key,)).fetchone()
            if not row or _time(now) < row[1]:
                raise ValueError("feedback requires prior seal")
            if not set([choice, *shown]).issubset(json.loads(row[0])['options']):
                raise ValueError("unknown option")
            old = conn.execute("SELECT key,body FROM events WHERE event=?", (event_id,)).fetchone()
            if old:
                previous = json.loads(old[1])
                previous.pop("exposure_checked", None)
                previous.pop("prior_advice", None)
                if old[0] != key or previous != event:
                    raise ValueError("feedback replay conflict")
                return False
            if owner_binding:
                # Stamp attribution in the transaction that serializes advice
                # release and feedback. Later advice cannot alter this event.
                if not shown and _exposed(conn, request_id, key):
                    event["shown"] = json.loads(row[0])["options"]
                body = _json(dict(event, exposure_checked=True))
            else:
                # Non-owner imports must preserve what the host had revealed
                # at the time of feedback, even when shown was left empty.
                body = _json(dict(event, prior_advice=_exposed(conn, request_id, key)))
            conn.execute("INSERT INTO events VALUES(?,?,?,?)", (event_id, key, body, now))
            return True
    except FileNotFoundError:
        raise ValueError("feedback requires prior seal") from None


def _learnable(conn, event, request_id, key, version):
    # Rooms are learned only through decision_samples and the live owner note.
    # Legacy events cannot prove consent or exposure after a choice reveals advice.
    if version.startswith("rooms:"):
        return False
    if (event.get("owner_binding") or event["source"] != "user"
            or event["scope"] != "project" or event["shown"]):
        return False
    if "prior_advice" in event:
        return event["prior_advice"] is False
    # Legacy imports have no transaction-time exposure stamp.
    return not _exposed(conn, request_id, key)


def outcomes(db, *, subject, project, request_id, version, learnable=False):
    """Internal audit only. Material recall requires a separate current grant."""
    path, key = _identity(db, subject, project, request_id, version)
    try:
        with _open(path) as conn:
            rows = conn.execute("SELECT body,known FROM events WHERE key=? ORDER BY rowid", (key,))
            events = [dict(json.loads(body), known_at=known) for body, known in rows]
            if learnable:
                return [e for e in events if _learnable(conn, e, request_id, key, version)]
    except FileNotFoundError:
        return []
    return events


_ROOM_OUTCOMES = {
    "professional": ("confirmed", "refuted"),
    "culture": ("helpful", "unhelpful"),
}


def room_feedback(db, *, subject, project, request_id, version, event_id, track, outcome,
                  source, source_version, now):
    """The host verifies source access at submission. Store no interpretation,
    profile or free-form verdict. Never add these signals to choice events.
    """
    path, key = _identity(db, subject, project, request_id, version)
    if (outcome not in _ROOM_OUTCOMES.get(_text(track), ())
            or not _time(source_version)):
        raise ValueError("invalid room feedback")
    event = _digest(key, track, _text(event_id))
    ref = _digest(key, track, _text(source), source_version)
    try:
        with _open(path, write=True) as conn:
            row = conn.execute("SELECT sealed FROM decisions WHERE key=?", (key,)).fetchone()
            if not row or _time(now) < row[0]:
                raise ValueError("feedback requires prior seal")
            conn.execute("CREATE TABLE IF NOT EXISTS room_events("
                         "event TEXT PRIMARY KEY, key TEXT NOT NULL, track TEXT NOT NULL,"
                         "ref TEXT NOT NULL, outcome TEXT NOT NULL, known INTEGER NOT NULL)")
            old = conn.execute("SELECT ref,outcome FROM room_events WHERE event=?", (event,)).fetchone()
            if old:
                if old != (ref, outcome):
                    raise ValueError("room feedback replay conflict")
                return False
            conn.execute("INSERT INTO room_events VALUES(?,?,?,?,?,?)",
                         (event, key, track, ref, outcome, now))
            return True
    except FileNotFoundError:
        raise ValueError("feedback requires prior seal") from None


def room_outcomes(db, *, subject, project, request_id, version, track, source, source_version, now):
    """Scoped audit for a single currently authorized source version."""
    if _text(track) not in _ROOM_OUTCOMES or not _time(source_version):
        raise ValueError("invalid room source")
    path, key = _identity(db, subject, project, request_id, version)
    ref = _digest(key, track, _text(source), source_version)
    try:
        with _open(path) as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                                "AND name='room_events'").fetchone():
                return []
            rows = conn.execute("SELECT event,outcome,known FROM room_events "
                                "WHERE key=? AND track=? AND ref=? AND known<=? ORDER BY known,rowid",
                                (key, track, ref, _time(now)))
            return [dict(event=event, track=track, outcome=outcome, known_at=known)
                    for event, outcome, known in rows]
    except FileNotFoundError:
        return []


@contextmanager
def private_partition(db, *, subject, project, write=False, create=False, timeout=5.0):
    """Open a scoped transaction for a trusted owner's non-executing decision records."""
    path, _ = _partition(db, subject, project)
    if create and not write:
        raise ValueError("initializing a partition requires explicit write access")
    with _open(path, create=create, write=write, timeout=timeout) as conn:
        if not write:
            conn.execute("BEGIN")  # consistent head and history across concurrent choices
        yield conn

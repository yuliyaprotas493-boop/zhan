"""Owner-edited preferences, scoped to one permanent identity in the personal journal."""
from batch2_protocol import Refusal, digest
from .dialogue_store import check, identifier, now

_LIMITS = {"instruction": 240, "note": 2000}
_DEPTHS = ("auto", "brief", "detailed")
_DEFAULTS = dict.fromkeys(_LIMITS, "") | {"answerDepth": "auto"}
_PAGE = 8
_EDITABLE = ("active", "candidate")
_CHANGED = "档案已有更新，请核对最新版本再保存。"


def _setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS member_preferences (
        actor TEXT NOT NULL, revision INTEGER NOT NULL, request TEXT UNIQUE NOT NULL,
        binding TEXT NOT NULL, at INTEGER NOT NULL, author TEXT NOT NULL, field TEXT NOT NULL,
        text TEXT NOT NULL, source INTEGER, PRIMARY KEY(actor,revision))""")
    db.execute("""CREATE INDEX IF NOT EXISTS preference_field
                  ON member_preferences(actor,field,revision DESC)""")


def _exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='member_preferences'").fetchone()


def _latest(db, actor, field):
    row = db.execute("""SELECT text FROM member_preferences WHERE actor=? AND field=?
                        ORDER BY revision DESC LIMIT 1""", (actor, field)).fetchone()
    return row[0] if row else _DEFAULTS.get(field, "")


def guidance(db, person):
    """Caller supplies the verified current profile and its authorized personal partition."""
    if person.get("status") not in _EDITABLE or not _exists(db):
        return ""
    # Deliberately never select notes, old versions or another seat holder's preferences.
    return _latest(db, person["id"], "instruction")[:_LIMITS["instruction"]]


def answer_depth(db, person):
    """Optional reply style only. Never forward free text as a model setting."""
    if person.get("status") not in _EDITABLE or not _exists(db):
        return "auto"
    depth = _latest(db, person["id"], "answerDepth")
    return depth if depth in _DEPTHS else "auto"


def _positive(n):
    return type(n) is int and 0 < n < 2**53


def _validate(body):
    check(isinstance(body, dict) and isinstance(body.get("actor"), str))
    if "change" not in body:
        check(set(body) <= {"actor", "before"} and _positive(body.get("before", 1)))
        return
    check(set(body) == {"actor", "requestId", "version", "change"} and identifier(body["requestId"])
          and isinstance(body["version"], str) and len(body["version"]) == 64 and body["version"].isascii())
    change = body["change"]
    check(isinstance(change, dict))
    if "restore" in change:
        check(set(change) == {"restore"} and _positive(change["restore"]))
        return
    check(set(change) == {"field", "text"} and isinstance(change["field"], str) and change["field"] in _DEFAULTS)
    if change["field"] == "answerDepth":
        check(change["text"] in _DEPTHS, "请选择按需、简洁或详细。")
        return
    limit = _LIMITS[change["field"]]
    text = change["text"]
    check(isinstance(text, str) and len(text) <= limit and
          all(c.isprintable() or c in "\r\n\t\u3000\u200d" for c in text), f"请使用最多 {limit} 字的普通文字。")


def _save(db, actor, body, version, revision, *, preserve=False):
    request = body["requestId"]
    prior = db.execute("SELECT binding FROM member_preferences WHERE request=?", (request,)).fetchone()
    if prior:
        check(prior[0] == digest(body), "这次请求与之前保存的内容不符。")
        return revision
    check(body["version"] == version, _CHANGED)
    change = body["change"]
    source = change.get("restore")
    if source:
        entry = db.execute("SELECT field,text FROM member_preferences WHERE actor=? AND revision=?",
                           (actor, source)).fetchone()
        check(entry, "找不到这个版本，请刷新核对。")
        field, text = entry
        if field == "answerDepth":
            check(text in _DEPTHS, "这个版本的回答深度无法核对。")
    else:
        field = change["field"]
        text = change["text"] if preserve or change["text"].strip() else ""
    check(text != _latest(db, actor, field), "当前内容已相同，无需重复保存。")
    db.execute("""INSERT INTO member_preferences(actor,revision,request,binding,at,author,field,text,source)
                  VALUES(?,?,?,?,?,'owner',?,?,?)""", (actor, revision+1, request, digest(body), now(), field, text, source))
    return revision+1


def _history(db, actor, before):
    rows = db.execute("""SELECT revision,at,author,field,text,source,
        (SELECT text FROM member_preferences prev WHERE prev.actor=p.actor AND prev.field=p.field
         AND prev.revision<p.revision ORDER BY prev.revision DESC LIMIT 1)
        FROM member_preferences p WHERE actor=? AND revision<? ORDER BY revision DESC LIMIT ?""",
        (actor, before, _PAGE+1)).fetchall()
    return [dict(revision=n, at=at, author=author, field=field, text=text, source=source,
                 previous=old if old is not None else _DEFAULTS[field])
            for n,at,author,field,text,source,old in rows[:_PAGE]], rows[_PAGE-1][0] if len(rows)>_PAGE else None


def handle(service, body):
    if getattr(service.host, "personal_space", False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    _validate(body)
    book = service.check()
    actor = body["actor"]
    person = service.profiles().get(actor)
    if not person or person["id"] != actor:
        raise Refusal("DISCUSSION_MEMBER_REQUIRED")
    editable = person["status"] in _EDITABLE
    write = "change" in body
    check(not write or editable, "成员已停用，当前只能查阅记录。")

    def stamp(n):
        return digest(["member-preferences-v1", book.binding, actor, n])

    with book._db(write=write) as db:
        if write:
            _setup(db)
        revision, current, history, cursor = 0, _DEFAULTS.copy(), [], None
        if write or _exists(db):
            revision = db.execute("SELECT max(revision) FROM member_preferences WHERE actor=?", (actor,)).fetchone()[0] or 0
            if write:
                revision = _save(db, actor, body, stamp(revision), revision)
            current = {field: _latest(db, actor, field) for field in _DEFAULTS}
            history, cursor = _history(db, actor, body.get("before", revision+1))
        if write:
            check(service.profiles().get(actor) == person, "成员状态已变化，请刷新核对。")
        # The dialogue service owns one verified engine and a shared reservation budget.
        # Inspect the current grant only. Opening a profile never starts or probes an engine.
        engine = dict(primary=service.available, enabled=bool(service.model), backup=None,
                      remaining=service._usage(db)["remaining"] if service.model else 0)
        return dict(version=1, actionAllowed=False, actor=actor, revision=revision, stamp=stamp(revision), engine=engine,
                    editable=editable, current=current, history=history, next=cursor)

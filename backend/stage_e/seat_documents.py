"""Private Orca Markdown imports, versioned by room, permanent member and filename."""
from hashlib import sha256
from json import loads
import re

from batch2_protocol import Refusal, digest
from . import member_preferences as versions
from .dialogue_store import check, identifier

_FILES = ("MEMORY.md", "SOUL.md")
_LIMIT = 65536
_REFERENCE = 1200
_PAGE = 12
_SECRET = re.compile(r'-----BEGIN [\w ]*PRIVATE KEY-----|["\x27]?(?:password|api[_-]?key|access[_-]?token|secret)["\x27]?\s*[:=]\s*\S+',re.I)


def _scope(room, actor, document):
    check(identifier(room) and isinstance(actor,str) and document in _FILES)
    return "doc:"+digest(["seat-document-v1",room,actor,document])


def _text(text):
    check(isinstance(text,str) and "\0" not in text and not re.search(r"[\ud800-\udfff]",text)
          and len(text.encode())<=_LIMIT,"请选择 64 KB 以内的 UTF-8 文本。")
    check(not _SECRET.search(text),"内容可能包含凭据，请先移除敏感信息。")
    return text


def _room(db, room, actor):
    row = db.execute("""SELECT r.people,l.archived FROM dialogue_rooms r
        LEFT JOIN dialogue_labels l ON l.room=r.id WHERE r.id=? AND r.kind IN ('group','swarm')""",(room,)).fetchone()
    check(row and actor in loads(row[0]),"请先选择已保存话题中的成员。")
    return not row[1]


def _version(db, scope, document, revision=None):
    if not versions._exists(db):
        return None
    row = db.execute("""SELECT revision,text,binding,at,source FROM member_preferences
        WHERE actor=? AND field=? AND (? IS NULL OR revision=?) ORDER BY revision DESC LIMIT 1""",
        (scope,document,revision,revision)).fetchone()
    if not row:
        return None
    n,text,binding,at,source = row
    # The stored request binding includes the owner's version stamp.
    seal = digest([scope,n,binding,sha256(text.encode()).hexdigest()])
    return dict(revision=n,text=text,seal=seal,at=at,source=source)


def _validate(body):
    fields = {"room","actor","document"}
    check(isinstance(body,dict) and fields<=set(body))
    scope = _scope(body["room"],body["actor"],body["document"])
    if "change" not in body:
        check(set(body)<=fields|{"revision","before"} and
              all(versions._positive(body[k]) for k in ("revision","before") if k in body))
        return scope
    change = body["change"]
    check(set(body)==fields|{"requestId","version","change"} and identifier(body["requestId"])
          and isinstance(body["version"],str) and re.fullmatch("[0-9a-f]{64}",body["version"])
          and isinstance(change,dict))
    if "restore" in change:
        check(set(change)=={"restore"} and versions._positive(change["restore"]))
    else:
        check(set(change)=={"field","text"} and change["field"]==body["document"])
        _text(change["text"])
    return scope


def handle(service, body):
    if getattr(service.host,"personal_space",False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    scope = _validate(body)
    book = service.check()
    actor,room,document = body["actor"],body["room"],body["document"]
    person = service.profiles().get(actor)
    check(person and person["id"]==actor)
    write = "change" in body

    def stamp(head):
        return digest([book.binding,scope,head["seal"] if head else None])

    with book._db(write=write) as db:
        editable = _room(db,room,actor) and person["status"] in versions._EDITABLE
        head = _version(db,scope,document)
        if write:
            check(editable,"成员已停用或话题已归档，只能查阅。")
            versions._setup(db)
            versions._save(db,scope,body,stamp(head),head["revision"] if head else 0,preserve=True)
            head = _version(db,scope,document)
            check(service.profiles().get(actor)==person,"成员状态已变化，请重新核对。")
        shown = head
        if "revision" in body:
            shown = _version(db,scope,document,body["revision"])
            check(shown,"找不到这个版本。")
        latest = head["revision"] if head else 0
        rows = db.execute("""SELECT revision,at,source FROM member_preferences
            WHERE actor=? AND field=? AND revision<? ORDER BY revision DESC LIMIT ?""",
            (scope,document,body.get("before",latest+1),_PAGE+1)).fetchall() if head else []
        return dict(version=1,actionAllowed=False,room=room,actor=actor,document=document,editable=editable,
                    stamp=stamp(head),latest=latest,shown=shown,limit=_REFERENCE,
                    history=[dict(revision=n,at=at,source=s) for n,at,s in rows[:_PAGE]],
                    next=rows[_PAGE-1][0] if len(rows)>_PAGE else None)


def _resolve(db,room,actor,document,revision,seal):
    scope = _scope(room,actor,document)
    check(versions._positive(revision))
    item = _version(db,scope,document,revision)
    check(item and item["seal"]==seal,"资料版本不符，请重新选择。")
    text = _text(item["text"])
    check(text.strip() and len(text.encode())<=_REFERENCE,"这份资料为空或太长，请选择较短的版本。")
    return dict(document=document,revision=revision,text=text)


def bind(db, body):
    """Inside the original send transaction, after replay detection."""
    ref = body["document"]
    check(isinstance(ref,dict) and set(ref)=={"actor","document","revision","seal"}
          and body["mode"]=="ask" and body["kind"] in ("group","swarm")
          and body["to"]==ref["actor"] and ref["actor"] in body["people"],
          "资料仅供本次单独点名所选成员时使用。")
    check(_room(db,body["room"],ref["actor"]),"已归档话题不能使用资料。")
    _resolve(db,body["room"],**ref)
    db.execute("""CREATE TABLE IF NOT EXISTS seat_document_refs(
        turn TEXT PRIMARY KEY,actor TEXT NOT NULL,document TEXT NOT NULL,revision INTEGER NOT NULL,seal TEXT NOT NULL)""")
    db.execute("INSERT INTO seat_document_refs VALUES(?,?,?,?,?)",
               (body["requestId"],ref["actor"],ref["document"],ref["revision"],ref["seal"]))


def material(db, key, person):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='seat_document_refs'").fetchone():
        return None
    row = db.execute("""SELECT t.room,d.document,d.revision,d.seal FROM seat_document_refs d
        JOIN dialogue_turns t ON t.id=d.turn JOIN dialogue_work w ON w.turn=d.turn AND w.actor=d.actor
        WHERE d.turn=? AND d.actor=? AND t.mode='ask' AND w.status='queued'""",(key,person["id"])).fetchone()
    if not row or person["status"] not in versions._EDITABLE or not _room(db,row[0],person["id"]):
        return None
    return _resolve(db,row[0],person["id"],*row[1:])

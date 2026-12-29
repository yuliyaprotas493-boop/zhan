"""Owner-only discussions. A note, a choice and a reported outcome are never execution grants."""
from contextlib import contextmanager
import json
import re
from time import time_ns
from unicodedata import category, normalize

from batch2_protocol import Refusal, digest
from orca.decision_record import private_partition
from .deliberation_advice import advise, reconsider
from .discussion_reply import follow_up


ORDER_WAIT_SECONDS = 30.0  # Only explicit order confirmations wait behind another submission.
_POLICY = "local-questions-v1"
_TOPIC = re.compile("d-[0-9a-f]{24}")
_FIELDS = {
    "fromCosts": {"costSnapshot"},
    "visibility": {"hidePreview"},
    "answer": {"question", "text"},
    "create": {"text"}, "revise": {"text"}, "option": {"option"}, "removeOption": {"option"},
    "evidence": {"text", "source", "position", "option"}, "retract": {"evidenceId"},
    "choose": {"option"}, "outcome": {"text", "impact"}, "clear": set(),
    "remember": {"outcomeRevision", "trigger"}, "forget": {"outcomeRevision"},
    "pause": set(), "resume": set(), "withdraw": set(),
}


def _check(condition):
    if not condition:
        raise ValueError("invalid or conflicting discussion change")


class _PrivateWording(ValueError):
    """The explicit local shortcut cannot publish words which require privacy."""


def _command(body, *, create):
    request = body.get("requestId")
    _check(isinstance(request, str) and re.fullmatch("[a-zA-Z0-9._:-]{1,128}", request))
    if create:
        _check(set(body) in ({"requestId", "text"}, {"requestId", "text", "hidePreview"},
                            {"requestId", "text", "requestedWork"}))
        hidden = body.get("hidePreview", False)
        _check(type(hidden) is bool)
        change = dict(kind="create", text=body["text"])
        if hidden:
            change["hidePreview"] = True
        if "requestedWork" in body:
            _check(body["requestedWork"] is True)
            change["requestedWork"] = True
        return request, 0, change
    _check("kind" in body and type(body.get("expectedRevision")) is int and body["expectedRevision"] > 0
           and body["kind"] not in ("create", "fromCosts"))
    return request, body["expectedRevision"], {k: v for k, v in body.items() if k not in ("expectedRevision", "requestId")}


def _validate(change):
    kind = change["kind"]
    _check(type(kind) is str and kind in _FIELDS)
    keys = set(change) - {"kind"}
    _check(keys == _FIELDS[kind] or (kind == "choose" and keys == {"option", "reason"})
           or (kind == "create" and keys == {"text", "hidePreview"} and change["hidePreview"] is True)
           or (kind == "create" and keys == {"text", "requestedWork"} and change["requestedWork"] is True))
    if kind == "fromCosts":
        from .decision_costs import check_snapshot
        check_snapshot(change["costSnapshot"])
        return
    for key in keys:
        value = change[key]
        if key in ("hidePreview", "requestedWork"):
            _check(type(value) is bool)
            continue
        if key == "outcomeRevision":
            _check(type(value) is int and value > 0)
            continue
        if key == "trigger":
            _check(type(value) is str and len(value) <= 128 and 2 <= len(value.strip()) <= 48
                   and not any(category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") for c in value)
                   and sum(c.isalnum() for c in _norm(value)) >= 2)
            continue
        limit = {"option": 80, "source": 180, "position": 12, "impact": 12, "evidenceId": 32}.get(key, 1024)
        _check(type(value) is str and len(value) <= limit and (key == "source" or value.strip())
               and all(c in "\n\r\t" or ord(c) >= 32 for c in value))
        if key == "option":
            _check(value == value.strip() and not any(c in value for c in "\n\r\t"))
    if kind == "outcome":
        _check(change["impact"] in ("confirmed", "refuted", "unclear"))
    if kind == "evidence":
        _check(change["position"] in ("support", "challenge"))


def _norm(text):
    return " ".join(normalize("NFKC", text).casefold().split())


# Only newly authored text can request privacy. Never scan a generated question,
# an earlier option selected again, or the advice captured at decision time.
_PRIVATE = re.compile(
    r"(?:请|帮我|替我|务必|需要|一定要|记得|严格|必须|先|要)(?:帮我|替我)?保密"
    r"|(?:^|[，。！？：；,.!?:;])保密(?:$|[，。！？：；,.!?:;])|请对[^，。！？]{1,12}保密"
    r"|(?:不要|别|请勿|禁止)(?:把|将|让)[^，。！？]{1,12}(?:首页|主页|列表|公开|显示|展示|看到)"
    r"|(?:不要|别|请勿|禁止)(?:放到|出现在|放上|列入)(?:首页|主页|列表)"
    r"|(?:不要|不想|不能|不许|禁止|别|请勿|勿|不)(?:让|再|把|将|在|放在|显示在|出现在|展示在)?"
    r"(?:首页|主页|列表|预览|展示|显示|公开|外传|透露|泄露|分享|告诉别人|让别人看到)"
    r"|(?:首页|主页|列表)(?:上)?(?:不要|请勿|别|不)(?:显示|展示|预览)"
    r"|(?:隐藏|收起|关闭)(?:首页|列表|这条|此条)?(?:预览|内容)|仅(?:我|自己)可见|只给我看|请勿外传"
)


def _private_request(change):
    fields = ("option",) if change["kind"] == "option" else ("text", "source", "reason", "trigger")
    return any(_PRIVATE.search("".join(_norm(change[field]).split())) for field in fields if field in change)


def _apply(view, change, at, *, advice_at_choice=None):
    _validate(change)
    kind = change["kind"]
    rev = view["revision"] + 1
    _check((rev == 1) == (kind in ("create", "fromCosts")))
    _check(view["status"] != "withdrawn")
    _check(view["status"] != "paused" or kind in ("resume", "withdraw", "forget"))
    if kind == "visibility":
        _check(view["hidePreview"] != change["hidePreview"])
        view["hidePreview"] = change["hidePreview"]
    elif not view.get("hidePreview"):
        view["hidePreview"] = change.get("hidePreview", False) or _private_request(change)
    name = change.get("option")
    if kind in ("removeOption", "choose", "evidence"):
        _check(name in view["options"])
    if kind in ("option", "removeOption", "evidence", "retract"):
        view["needsReview"] = view["selected"] is not None
    if kind == "fromCosts":
        source = change["costSnapshot"]
        view.update(original=source["original"], text=f'使用 {source["months"]} 个月，哪种方案更合适？',
                    costSnapshot=source, options=[q["name"] for q in source["options"]],
                    evidence=[], selected=None, reason=None, needsReview=False, pins=[])
    elif kind in ("create", "revise"):
        if kind == "create":
            view["original"] = change["text"]
        else:
            _check(change["text"] != view["text"])
        # A changed brief can change the meaning of every prior alternative.
        view.pop("costSnapshot", None)
        view.update(text=change["text"], options=[], evidence=[], selected=None, reason=None, needsReview=False, pins=[])
    elif kind == "option":
        _check(len(view["options"]) < 8 and _norm(name) not in {_norm(o) for o in view["options"]})
        view["options"].append(name)
    elif kind == "removeOption":
        view["options"].remove(name)
        view["evidence"] = [r for r in view["evidence"] if r["option"] != name]
        if view["selected"] == name:
            view.update(selected=None, reason=None, needsReview=False)
    elif kind == "evidence":
        _check(len(view["evidence"]) < 64)
        entry = {k: change[k] for k in _FIELDS[kind]}
        _check(all(any(r[k] != v for k, v in entry.items()) for r in view["evidence"]))
        view["evidence"].append(dict(id=f"e-{rev}", **entry))
    elif kind == "retract":
        _check(any(r["id"] == change["evidenceId"] for r in view["evidence"]))
        view["evidence"] = [r for r in view["evidence"] if r["id"] != change["evidenceId"]]
    elif kind == "choose":
        _check(name != view["selected"] or view["needsReview"])
        view.update(selected=name, reason=change.get("reason"), needsReview=False)
    elif kind == "clear":
        _check(view["selected"] is not None)
        view.update(selected=None, reason=None, needsReview=False)
    elif kind == "outcome":
        _check(view["selected"] is not None and not view["needsReview"])
        view["outcomes"].append(dict(at=at, revision=rev, option=view["selected"], impact=change["impact"],
                                     text=change["text"], source="owner", verified=False))
        if change["impact"] == "refuted":
            view["needsReview"] = True
    elif kind in ("remember", "forget"):
        number = change["outcomeRevision"]
        exists = any(pin["outcomeRevision"] == number for pin in view["pins"])
        if kind == "remember":
            # Only an actual feedback event on this brief, never an older
            # direction or a caller-supplied result. Preserve the original text.
            start = next(e["revision"] for e in reversed(view["history"]) if e["kind"] in ("create", "revise", "fromCosts"))
            _check(not exists and start < number < rev and view["history"][number - 1]["kind"] == "outcome")
            view["pins"].append(dict(outcomeRevision=number, trigger=change["trigger"].strip()))
        else:
            _check(exists)
            view["pins"] = [pin for pin in view["pins"] if pin["outcomeRevision"] != number]
    elif kind == "pause":
        view["status"] = "paused"
    elif kind == "resume":
        _check(view["status"] == "paused")
        view["status"] = "open"
    elif kind == "withdraw":
        view.pop("costSnapshot", None)
        view.update(status="withdrawn", selected=None, reason=None, needsReview=False, options=[], evidence=[], pins=[])
    item = dict(at=at, revision=rev, **change)
    if advice_at_choice is not None:
        item["adviceAtChoice"] = advice_at_choice
    view["history"].append(item)
    view.update(revision=rev, updatedAt=at)


def _advice(view):
    if view["status"] == "withdrawn":
        return None
    if "costSnapshot" in view:
        from .deliberation_advice import priced_options
        assessment = priced_options(view)
    else:
        assessment = advise(view["text"], view["options"], view["evidence"], view["selected"])
    # A display setting is not an answer and must not displace the latest reply.
    thread = dict(view, history=[e for e in view["history"] if e["kind"] != "visibility"])
    return follow_up(thread, reconsider(thread, assessment))


class Deliberations:
    """One journal in the existing private decision partition. No worker/dispatch dependency."""

    def __init__(self, host, *, create):
        self.host = host
        # A process-local invalidation hint. Never serialize a topic, count or id.
        self.revision_hint = object()
        self.authorize = host.check_discussion_grant
        self.binding = digest(["discussion-v1", host.scope, host.roster_ref])
        if create:
            with self._db(write=True, create=True) as db:
                db.execute("CREATE TABLE IF NOT EXISTS topics(id TEXT PRIMARY KEY, version INTEGER NOT NULL,"
                           "head TEXT NOT NULL, updated INTEGER NOT NULL)")
                db.execute("CREATE TABLE IF NOT EXISTS notes(topic TEXT NOT NULL, version INTEGER NOT NULL,"
                           "request TEXT UNIQUE NOT NULL, body TEXT NOT NULL, PRIMARY KEY(topic,version))")

    @contextmanager
    def _db(self, *, write=False, create=False, timeout=5.0):
        if self.authorize() is not True:
            raise Refusal("DISCUSSION_GRANT_REQUIRED")
        with private_partition(self.host.root / "local.db", subject="local-owner:" + self.binding,
                               project=self.host.scope["project_id"], write=write, create=create, timeout=timeout) as db:
            yield db
            if self.authorize() is not True:
                raise Refusal("DISCUSSION_GRANT_REVOKED")
        if write:
            self.revision_hint = object()
        if self.authorize() is not True:
            raise Refusal("DISCUSSION_GRANT_REVOKED")

    def _read(self, db, topic):
        if not _TOPIC.fullmatch(topic):
            raise KeyError(topic)
        row = db.execute("SELECT version,head,updated FROM topics WHERE id=?", (topic,)).fetchone()
        if not row:
            raise KeyError(topic)
        view = dict(id=topic, revision=0, status="open", outcomes=[], history=[], actionAllowed=False)
        prev = digest([self.binding, topic])
        for rev, req, raw in db.execute("SELECT version,request,body FROM notes WHERE topic=? ORDER BY version", (topic,)):
            event = json.loads(raw)
            _check(event["prev"] == prev and event["version"] == rev == view["revision"] + 1
                   and event["request"] == req and event["policy"] == _POLICY)
            prev = digest(event)
            _apply(view, event["change"], event["at"], advice_at_choice=event.get("adviceAtChoice"))
        _check((view["revision"], prev, view.get("updatedAt")) == row and row[0] > 0)
        return view, prev

    def _present(self, db, view):
        # Same private partition and read snapshot. Material is projected on
        # demand and never copied to another topic, an assessment or a grant.
        matches = []
        if view["status"] == "open":
            text = _norm(view["text"])
            options = {_norm(option) for option in view["options"]}
            # Coarse prefilter only. Replay and authenticate the entire source
            # before reading any trigger, including subsequent revocations.
            rows = db.execute("SELECT DISTINCT topic FROM notes WHERE topic!=? AND instr(body,?)>0",
                              (view["id"], '"remember"'))
            for topic, in rows:
                source, _ = self._read(db, topic)
                if source["status"] != "open" or source["hidePreview"] or not source["pins"]:
                    continue
                outcomes = {r["revision"]: r for r in source["outcomes"]}
                for pin in source["pins"]:
                    key = _norm(pin["trigger"])
                    if key in text or key in options:
                        record = outcomes[pin["outcomeRevision"]]
                        matches.append(dict(topicId=topic, **pin, option=record["option"], text=record["text"],
                                            impact=record["impact"], at=record["at"], verified=False))
            matches.sort(key=lambda r: (-r["at"], r["topicId"], -r["outcomeRevision"]))
        detail = dict(view, advice=_advice(view), reminderMatches=matches)
        desk=getattr(getattr(self.host,"workbench",None),"project_shelf",None)
        if desk and desk.info.get("commission") is True:
            from . import personal_intake, text_scope
            if personal_intake._eligible(view) and text_scope.is_rule(view["text"]):
                detail["textRevisionReady"]=True
        if view["history"][0].get("requestedWork"):
            from .discussion_order import local_order
            order = local_order(self, view)
            if order:
                detail["localOrder"] = order
        return detail

    def read(self, topic):
        with self._db() as db:
            if topic:
                view, _ = self._read(db, topic)
                return self._present(db, view)
            if db.execute("SELECT 1 FROM notes n LEFT JOIN topics t ON t.id=n.topic "
                          "WHERE t.id IS NULL LIMIT 1").fetchone():
                raise RuntimeError("incomplete discussion directory")
            items = []
            for subject, in db.execute("SELECT id FROM topics ORDER BY updated DESC,id"):
                data, _ = self._read(db, subject)
                item = {k: data[k] for k in ("id", "text", "revision", "updatedAt", "status", "needsReview", "selected")}
                if data["hidePreview"]:
                    item.update(text="已隐藏的想法", selected=None, hidePreview=True)
                items.append(item)
            return dict(items=items, actionAllowed=False)

    def record(self, topic, body):
        wording="wording" in body
        if wording:
            from . import text_scope
            desk=getattr(getattr(self.host,"workbench",None),"project_shelf",None)
            _check(desk and desk.info.get("commission") is True)
            _check(set(body)==({"requestId","wording","expectedRevision"} if topic else {"requestId","wording"}))
            text=text_scope.wording(body["wording"])
            body=dict(requestId=body["requestId"],text=text,**(
                dict(kind="revise",expectedRevision=body["expectedRevision"]) if topic else {}))
        request, rev, change = _command(body, create=not topic)
        if wording and _private_request(change):
            raise _PrivateWording()
        return self._store(topic, rev, change, digest([self.binding, request]),wording=wording)

    def from_costs(self, body):
        """One private discussion per approved delivery and term. Never trust browser totals."""
        from .decision_costs import snapshot
        _check(set(body) == {"goalId", "capsule", "months"})
        source = snapshot(self.host, body["goalId"], body["capsule"], body["months"])
        key = digest([self.binding, "costs-v1", source["goalId"], source["capsule"], source["months"]])
        return self._store("", 0, dict(kind="fromCosts", costSnapshot=source), key)

    def _store(self, topic, rev, change, key, *, wording=False):
        _validate(change)
        if not topic:
            topic = "d-" + key[:24]
        with self._db(write=True) as db:
            existing = db.execute("SELECT topic,version,body FROM notes WHERE request=?", (key,)).fetchone()
            if existing:
                _check(existing[:2] == (topic, rev+1) and json.loads(existing[2])["change"] == change)
                view, _ = self._read(db, topic)
                return self._present(db, view)
            if not rev:
                _check(not db.execute("SELECT 1 FROM topics WHERE id=?", (topic,)).fetchone())
                if change.get("requestedWork"):
                    # Retain the owner's intent only on unmatched local orders.
                    # A repeat must replay the original event, even if the vocabulary changes.
                    from .project_intent import match_objective
                    original = change["text"].strip()
                    approved = getattr(self.host, "approved_objective", None)
                    _check(approved and original != approved and
                           original not in getattr(self.host, "approved_options", {}) and
                           match_objective(self.host, original) is None)
                view = dict(id=topic, revision=0, status="open", outcomes=[], history=[], actionAllowed=False)
                prev = digest([self.binding, topic])
            else:
                view, prev = self._read(db, topic)
                if wording:
                    from . import personal_intake, text_scope
                    _check(rev==1 and personal_intake._eligible(view) and not text_scope.is_rule(view["text"]))
            _check(view["revision"] == rev)
            if change["kind"] == "answer":
                # Bind new replies to the question actually displayed. Old questions
                # are part of the event chain and never re-generated on replay.
                _check(view["status"] == "open" and change["question"] == _advice(view)["question"])
            now = time_ns() // 1_000_000
            event = dict(version=rev+1, at=now, request=key, policy=_POLICY, change=change, prev=prev)
            if change["kind"] == "choose":
                event["adviceAtChoice"] = _advice(view)
            _apply(view, change, now, advice_at_choice=event.get("adviceAtChoice"))
            db.execute("INSERT INTO notes VALUES(?,?,?,?)", (topic, rev+1, key, json.dumps(event, ensure_ascii=False)))
            db.execute("INSERT INTO topics VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                       "version=excluded.version,head=excluded.head,updated=excluded.updated",
                       (topic, rev+1, digest(event), now))
            return self._present(db, view)


def dispatch(host, relative, body):
    book = getattr(host, "deliberations", None)
    if book is None:
        raise Refusal("DISCUSSION_GRANT_REQUIRED")
    topic, sep, action = relative.partition("/")
    if relative == "quote-preview" and body is not None:
        from .quote_sheet import preview
        # A local calculation is never a delivered capsule or a journal write.
        if book.authorize() is not True:
            raise Refusal("DISCUSSION_GRANT_REQUIRED")
        try:
            draft = preview(body)
        except ValueError as err:
            if book.authorize() is not True:
                raise Refusal("DISCUSSION_GRANT_REVOKED")
            return 400, dict(error=str(err), actionAllowed=False), "json"
        if book.authorize() is not True:
            raise Refusal("DISCUSSION_GRANT_REVOKED")
        result = dict(draft=draft, actionAllowed=False, verified=False)
    elif not relative or (topic and action == "events" and body is not None):
        try:
            result = book.read("") if body is None else book.record(topic, body)
        except _PrivateWording:
            if book.authorize() is not True:
                raise Refusal("DISCUSSION_GRANT_REVOKED")
            return 400, dict(error="privateWording", actionAllowed=False), "json"
    elif relative == "from-costs" and body is not None:
        result = book.from_costs(body)
    elif topic and not sep and body is None:
        result = book.read(topic)
    elif topic and action == "orders" and body is not None:
        from .discussion_order import submit
        result = submit(book, topic, body)
    else:
        return 404, {"error": "unsupported discussion operation"}, "json"
    return 200, result, "json"

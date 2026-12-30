"""Private V9 owner authorizations for CrewVela. No external dispatch or shared credentials."""
from contextlib import ExitStack
from dataclasses import dataclass
import os
import re
from pathlib import Path
import stat
import subprocess
import sys
import threading
from time import monotonic
from uuid import uuid4

from batch2_protocol import digest
from . import crewvela_pair as pair
from .dialogue_store import Conflict, check, encode, identifier, now
from .legacy_source import _document, _sensitive
from .snapshot_selection import _owner

_WORKER = Path(__file__).resolve().parents[2]/"scripts"/"zhan_crewvela_pair.py"
_STALE = "本机群答记录有变化，请重新核对。"
_FAILED = "本机群答原件暂时无法核对，未继续发送。"
_QUESTION = "请写一句 1 至 80 字的中文问题，不含空格、网址、凭据或命令。"
_LIMIT = "本机群答剩余次数不足，未发送。"


@dataclass(frozen=True)
class _Configuration:
    engine: Path
    alternate: Path
    tools: tuple
    limit: int


def configure(chat, tools, limit):
    """Accept only explicit startup paths. The worker checks and mounts the same pinned assets by fd."""
    try:
        engine, alternate = chat["root"], chat["alternate"]
        if not (type(limit) is int and 1 <= limit <= 1000 and len(tools) == 3
                and pair.assets.verify(engine)["fingerprint"] == pair.assets.FINGERPRINT
                and pair.assets.verify(alternate)["fingerprint"] == pair.assets.CODER_FINGERPRINT
                and all(os.access("/usr/bin/"+tool, os.X_OK) for tool in ("bwrap", "git", "openssl"))):
            raise ValueError
        with ExitStack() as stack:
            for path, size, pin in zip(tools, (215845040, 317412152, 24831642),
                                       (pair.PIN, pair.codex.PIN, pair.codex.RUNTIME), strict=True):
                if not path.is_absolute() or path.resolve(strict=True) != path:
                    raise ValueError
                f = stack.enter_context(os.fdopen(os.open(path, os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK), "rb"))
                info = os.fstat(f.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                        or info.st_mode & 0o7022 or (path != tools[2] and not info.st_mode & 0o100)):
                    raise ValueError
                pair.codex.check_file(f, size, pin)
        return _Configuration(engine, alternate, tuple(tools), limit)
    except (KeyError, OSError, ValueError, TypeError, AttributeError):
        raise ValueError("请核对两套模型、三份官方原件、隔离条件和本机群答的累计上限（1 至 1000 次）。") from None


def _validate(body):
    check(type(body) is dict and identifier(body.get("requestId")) and identifier(body.get("revision")), _STALE)
    if body.get("op") == "stop":
        check(set(body) == {"op","requestId","revision"}, _STALE)
        return
    keys = {"op","requestId","revision","choice","text","maxCalls"}
    check(set(body) in (keys, keys | {"citation"}) and body["op"] == "start"
          and type(body["choice"]) is str and body["choice"] in pair.CHOICES
          and type(body["maxCalls"]) is int and body["maxCalls"] == len(pair.CHOICES[body["choice"]]), _STALE)
    _question(body["text"])
    if "citation" in body:
        _citation(body)


def _citation(body):
    cite = body["citation"]
    check(type(cite) is dict and set(cite) == {"requestId","client","replyDigest","question","quote"}
          and body["maxCalls"] == 1 and identifier(cite["requestId"]) and cite["requestId"] != body["requestId"]
          and cite["client"] in ("OpenCode","Codex") and type(cite["replyDigest"]) is str
          and re.fullmatch("[a-f0-9]{64}", cite["replyDigest"])
          and all(type(cite[k]) is str and cite[k] for k in ("question","quote")), _STALE)
    header = f'问「{cite["question"]}」答「{cite["quote"]}」。'
    check(body["text"].startswith(header) and len(body["text"]) > len(header), _STALE)


def _source(db, book, cite, before=None):
    """Recover both excerpts from a prior sealed pair receipt, never from a UI label."""
    row = db.execute("SELECT rowid,request,at,reserved,receipt,binding FROM crewvela_questions WHERE id=?",
                     (cite["requestId"],)).fetchone()
    check(row and row[4] is not None and (before is None or row[0] < before), _FAILED)
    _, request, at, cost, raw, seal = row
    parent = _document(request.encode())
    _validate(parent)
    check(parent["op"] == "start" and parent["requestId"] == cite["requestId"] and cost == parent["maxCalls"]
          and _binding(book, parent, at, raw) == seal and cite["question"] in parent["text"], _FAILED)
    verified = _report(raw, parent)
    check(any(answer["client"] == cite["client"] and answer["replyDigest"] == cite["replyDigest"]
              and cite["quote"] in answer["text"] for answer in verified["answers"]), _FAILED)


def _question(value):
    try:
        text = pair._question(value)
    except (TypeError, ValueError):
        raise Conflict(_QUESTION) from None
    check(not _sensitive(text) and not any(c in text for c in "`$;&"), _QUESTION)
    return text


def _run(config, body, current):
    """Read only the question via stdin. A parent exit tears down the network namespace."""
    cmd = [sys.executable, "-IB", str(_WORKER), "--worker", str(os.getpid()),
           "--enable-local", "--crew-local", *config.tools,
           "--limit", str(body["maxCalls"]), "--choice", body["choice"]]
    lanes = pair.CHOICES[body["choice"]]
    if pair.MEMBER in lanes:
        cmd.extend(["--engine", config.engine])
    if "codex" in lanes:
        cmd.extend(["--alternate", config.alternate])
    check(current(), _STALE)
    with subprocess.Popen(cmd, env={"PATH":"/usr/bin","LANG":"C.UTF-8"}, cwd="/", stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
        payload = body["text"].encode()
        deadline = monotonic() + 1010
        try:
            while True:
                try:
                    raw = child.communicate(payload, timeout=1)[0]
                    break
                except subprocess.TimeoutExpired:
                    payload = None
                    check(monotonic() < deadline and current(), _STALE)
            check(child.returncode == 0 and 0 < len(raw) <= 262144 and current(), _FAILED)
            return raw
        finally:
            if child.poll() is None:
                child.kill()


def _exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='crewvela_questions'").fetchone()


def _setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS crewvela_questions (
        id TEXT PRIMARY KEY, request TEXT NOT NULL, at INTEGER NOT NULL,
        reserved INTEGER NOT NULL CHECK(reserved IN (1,2)), receipt BLOB, binding TEXT NOT NULL)""")


def _binding(book, body, at, raw):
    return digest(["crewvela/v1", book.binding, body, at, pair.sha256(raw).hexdigest() if raw else None])


def _purchase(question):
    from .dialogue_totals import purchase
    normalized = question
    # The shared parser expects quantity and unit price in separate clauses.
    # Split only one closed purchase. Mixed units, optional costs or discounts
    # must not turn into an assertion about the owner's balance.
    match = re.fullmatch(
        r"([一-龥]{0,10}预算[0-9]{1,10}元)，(每[本件个][0-9]{1,10}元)(买[0-9]{1,10}[本件个])，"
        r"(?:一句话)?说明结余和是否超支。?",question)
    if match:
        normalized = "，".join(match.groups())+"，余额多少元？"
    return normalized, purchase(normalized)


def _calculate(body, revision):
    """One owner-requested calculation. No execution, ledger row or automatic follow-on."""
    from .dialogue_totals import display
    check(set(body)=={"op","revision","text"} and body["revision"]==revision, _STALE)
    _, order = _purchase(_question(body["text"]))
    answer = None
    if order:
        spent = order.count*order.price
        left = order.cap-spent
        summary = ("结余 "+display(left)+" 元" if left>0 else
                   "超支 "+display(-left)+" 元" if left<0 else "正好用完预算")
        answer = "支出 "+display(spent)+" 元，"+summary+"。"+order.calculation()+"。"
    return dict(version=1, revision=revision, calls=0, actionAllowed=False, liveDispatch=False, calculation=answer)


def _checks(question, answers):
    """Closed single-purchase arithmetic only. Never replace either client's actual text."""
    from .dialogue_math import discrepancies
    from .dialogue_totals import cross_check
    normalized, order = _purchase(question)
    notes = []
    if order:
        notes.append("按提问复算，"+order.calculation()+"。")
    for row in answers:
        text, client = row["text"], row["client"]
        check_result = cross_check(normalized, text)
        if order and not check_result:
            exact = re.fullmatch(r"(?:预算)?(?:结余|余额|还剩)(?:为|是|：|:)?([0-9]{1,10}(?:\.[0-9]{1,2})?元)"
                                 r"(?:，(?:未|没有|不)超支)?。?", text)
            if exact:
                check_result = cross_check(normalized, "余额"+exact[1])
                if check_result and check_result.get("attention"):
                    notes.append(f"{client} 写的 {exact[1][:-1]} 元与复算结果不同。")
                    continue
        if check_result and check_result.get("attention"):
            notes.append(client+" 的答复需核对。"+check_result["note"])
        else:
            notes.extend(client+" 的答复需核对。"+note for note in discrepancies(text))
    return notes


def _report(raw, body):
    result = pair.verify(_document(raw), body["text"], body["choice"], body["maxCalls"])
    # A follow-up may ask about a different purchase. Check its reply for
    # arithmetic issues without attributing the quoted budget to a new order.
    result["checks"] = _checks("" if "citation" in body else body["text"], result["answers"])
    check(not _sensitive(result), _FAILED)
    return result


class _Crew:
    def __init__(self, service):
        self.service = service
        self.owner = _owner(service)
        self.config = getattr(self.owner[1], "crew_config", None)
        self.revision = str(uuid4())
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.active = None
        self.thread = None

    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def close(self):
        self.cancel.set()
        if self.thread:
            self.thread.join()

    def _book(self):
        host, wb, book, binding = _owner(self.service)
        check(host is self.owner[0] and wb is self.owner[1] and book is self.owner[2] and binding == self.owner[3]
              and getattr(wb, "crew_config", None) is self.config, _STALE)
        return book

    def _records(self, db, book):
        used = reserved = 0
        rows, unresolved = [], set()
        if _exists(db):
            for serial, key, request, at, cost, raw, seal in db.execute(
                    "SELECT rowid,id,request,at,reserved,receipt,binding FROM crewvela_questions ORDER BY rowid DESC"):
                body = _document(request.encode())
                _validate(body)
                check(body["op"] == "start" and body["requestId"] == key and cost == body["maxCalls"]
                      and _binding(book, body, at, raw) == seal, _FAILED)
                row = dict(requestId=key, at=at, choice=body["choice"], text=body["text"], maxCalls=cost)
                if raw is None:
                    reserved += cost
                    unresolved.update((member, body["text"]) for member in pair.CHOICES[body["choice"]])
                    row.update(state="running" if key == self.active else "uncertain")
                else:
                    used += cost
                    if len(rows) < 12:
                        row.update(state="answered", **_report(raw, body))
                if len(rows) < 12:
                    if "citation" in body:
                        _source(db, book, body["citation"], serial)
                        row["citation"] = body["citation"]
                    rows.append(row)
        return used, reserved, rows, unresolved

    def _view(self):
        book = self._book()
        with book._db() as db:
            used, reserved, items, _ = self._records(db, book)
        limit = self.config.limit if self.config else 0
        self._book()
        return dict(version=1, liveDispatch=False, actionAllowed=False, enabled=bool(self.config),
                    revision=self.revision, used=used, reserved=reserved, limit=limit,
                    remaining=max(0,limit-used-reserved), items=items)

    def _work(self, body, at):
        def current():
            return not self.cancel.is_set() and self._book() is self.owner[2]
        try:
            raw = _run(self.config, body, current)
            _report(raw, body)
            with self.lock:
                book = self._book()
                check(current(), _STALE)
                with book._db(write=True) as db:
                    changed = db.execute(
                        "UPDATE crewvela_questions SET receipt=?,binding=? WHERE id=? AND receipt IS NULL AND binding=?",
                        (raw, _binding(book, body, at, raw), body["requestId"], _binding(book, body, at, None)))
                    check(changed.rowcount == 1 and current(), _STALE)
        except Exception:
            # The reservation itself is the owner's durable unknown outcome. Never retry or release it.
            pass
        finally:
            with self.lock:
                self.active = None
                self.revision = str(uuid4())

    def _submit(self, body):
        book = self._book()
        check(self.config is not None, "未启用本机群答。")
        key = body["requestId"]
        if body["op"] == "stop":
            check(self.active == key and body["revision"] == self.revision, _STALE)
            self.cancel.set()
            return
        with book._db(write=True) as db:
            _setup(db)
            prior = db.execute("SELECT request FROM crewvela_questions WHERE id=?", (key,)).fetchone()
            if prior is not None:
                check(_document(prior[0].encode()) == body, _STALE)
                return
            check(body["revision"] == self.revision and not self.busy(), _STALE)
            used, reserved, _, unresolved = self._records(db, book)
            check(all((member, body["text"]) not in unresolved for member in pair.CHOICES[body["choice"]]),
                  "同一提问的结果还不清楚，不能重复发送。")
            check(used+reserved+body["maxCalls"] <= self.config.limit, _LIMIT)
            if "citation" in body:
                _source(db, book, body["citation"])
            at = now()
            db.execute("INSERT INTO crewvela_questions VALUES(?,?,?,?,NULL,?)",
                       (key, encode(body), at, body["maxCalls"], _binding(book, body, at, None)))
            self._book()
        self.revision = str(uuid4())
        self.active = key
        self.cancel.clear()
        self.thread = threading.Thread(target=self._work, args=(body,at), name="crewvela-local", daemon=True)
        try:
            self.thread.start()
        except RuntimeError:
            self.active = self.thread = None
            raise Conflict(_FAILED) from None

    def handle(self, body):
        with self.lock:
            if type(body) is dict and body.get("op")=="calculate":
                self._book()
                return _calculate(body,self.revision)
            if body is not None:
                _validate(body)
                self._submit(body)
            return self._view()


def handle(service, body):
    with service.lock:
        if not hasattr(service, "crew"):
            service.crew = _Crew(service)
        crew = service.crew
    try:
        return crew.handle(body)
    except Conflict:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RecursionError):
        raise Conflict(_FAILED) from None

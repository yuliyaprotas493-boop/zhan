"""One explicit, owner-scoped quota read. No timers, account discovery or disk cache."""
from collections import Counter
from dataclasses import dataclass, field
import json
from pathlib import Path
from secrets import token_hex
import subprocess
import sys

from batch2_protocol import Refusal
from .dialogue_store import check, now
from .funding_view import _TTL, _at, _provider_window as _rows
from .snapshot_selection import _owner

_ALLOWED = ("minimax","minimax-io","glm","glm-cn","opencode-go","qoder","qoder-cn","kimi")
_FAMILY = {"minimax-io":"minimax","glm-cn":"glm"}
_FAILURES = ("unavailable","pending_registration","denied","limited","timeout","read_failed")
_STALE = "查询记录已变化，请先查看本机记录。"


@dataclass
class _Session:
    witness: tuple
    allowed: tuple
    revision: str = field(default_factory=lambda:token_hex(16))
    readings: dict = field(default_factory=dict)
    running: str | None = None


def _session(service):
    host, wb, book, binding = _owner(service)
    allowed = getattr(wb,"quota_providers",())
    if type(allowed) is not tuple or any(name not in _ALLOWED for name in allowed):
        raise Refusal("QUOTA_SCOPE_INVALID")
    allowed = tuple(name for name in _ALLOWED if name in allowed)
    witness = (host,wb,book,binding,wb.session)
    current = getattr(service,"_quota_access",None)
    if not current:
        current = service._quota_access = _Session(witness,allowed)
    if (any(a is not b for a,b in zip(current.witness[:3],witness[:3]))
            or current.witness[3:]!=witness[3:] or current.allowed!=allowed):
        service._quota_access = None
        raise Refusal("DISCUSSION_GRANT_REVOKED")
    return current


def _failure(source, status, at):
    return dict(source=source,status=status,checkedAt=at,expiresAt=None,rows=[])


def _view(session):
    at = now()
    for name,row in session.readings.items():
        if row["checkedAt"]>at or row["status"]=="ok" and row["expiresAt"]<=at:
            session.readings[name] = _failure(name,"expired",min(at,row["checkedAt"]))
            session.revision = token_hex(16)
    return dict(version=1,actionAllowed=False,liveDispatch=False,readAt=at,
                allowed=list(session.allowed),revision=session.revision,running=session.running,
                readings=list(session.readings.values()))


def _project(source, completed, started, at):
    if len(completed.stdout)>65536 or completed.returncode not in (0,1):
        raise ValueError
    doc = json.loads(completed.stdout)
    item, = doc["providers"]
    provider = _FAMILY.get(source,source)
    if (item["provider"]!=provider or item.get("source",provider)!=source
            or not started<=_at(doc["fetched_at"])<=at):
        raise ValueError
    status, lanes = item["status"],item["lanes"]
    if (completed.returncode==1 and status in _FAILURES and item["ok"] is False
            and lanes==[] and set(doc["pending"])=={provider}):
        return _failure(source,status,at)
    if (completed.returncode!=0 or status!="ok" or item["ok"] is not True or doc["pending"]!={}
            or type(lanes) is not list or not 1<=len(lanes)<=16):
        raise ValueError
    rows = []
    for lane in lanes:
        window = list(_rows(provider,lane,at))
        if not window:
            raise ValueError
        rows.extend(window)
    repeated = Counter(row["name"] for row in rows)
    for index,row in enumerate(rows,1):
        if repeated[row["name"]]>1:
            row["name"] = f"第 {index} 项 "+row["name"]
    end = min([started+_TTL]+[r["at"] for r in rows if r["at"] is not None])
    if end<=at:
        return _failure(source,"expired",at)
    return dict(source=source,status="ok",checkedAt=at,expiresAt=end,rows=rows)


def _read(source):
    root = Path(__file__).resolve().parents[2]
    tool = root/("tools" if (root/"start.py").is_file() else "scripts")/"zhan_quota_snapshot.py"
    # Fresh isolated process. The pre-existing adapter changes sys.path and
    # consumes a system connector; neither belongs in the long-lived V9 server.
    started = now()
    try:
        result = subprocess.run([sys.executable,"-IB",str(tool),"--read-once","--provider",source,"--json"],
                                cwd=root,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL,timeout=8)
        return _project(source,result,started,now())
    except subprocess.TimeoutExpired:
        return _failure(source,"timeout",now())
    except (OSError,subprocess.SubprocessError,KeyError,TypeError,ValueError,RecursionError,ArithmeticError):
        return _failure(source,"read_failed",now())


def handle(service,body):
    check(type(body) is dict and body.get("op")=="quota")
    with service.lock:
        session = _session(service)
        view = _view(session)
        if body=={"op":"quota"}:
            return view
        check(set(body)=={"op","action","expected","source"} and body["action"] in ("read","clear"))
        source = body["source"]
        check(session.running is None and body["expected"]==session.revision,_STALE)
        if source not in session.allowed:
            raise Refusal("QUOTA_PROVIDER_NOT_ENABLED")
        if body["action"]=="clear":
            check(source in session.readings,_STALE)
            del session.readings[source]
            session.revision = token_hex(16)
            return _view(session)
        # Consume the version before any I/O. A lost reply, another window or
        # a duplicate click must not send another request or expose an old value.
        session.readings.pop(source,None)
        session.running = source
        session.revision = token_hex(16)
    try:
        reading = _read(source)
        with service.lock:
            if _session(service) is not session:
                raise Refusal("DISCUSSION_GRANT_REVOKED")
            session.readings[source] = reading
            session.running = None
            session.revision = token_hex(16)
            return _view(session)
    except BaseException:
        with service.lock:
            if getattr(service,"_quota_access",None) is session:
                service._quota_access = None
        raise

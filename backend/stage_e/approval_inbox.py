"""Private, explicitly enabled local hooks. Only publish a single refusal.

The desktop supplies both the fixed owner-space path and the live authority
check. Neither a snapshot nor a callback can choose a destination or a reply.
"""
from collections import Counter
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import re
import secrets
import stat

from verification.review_sources import digest, encode, unique
from .dialogue_store import Conflict, now

_PLAIN = {"claude-code", "codex", "qoder", "qoder-cn", "zcode"}
_KINDS = {"permission", "question", "plan"}
_NAME = re.compile(r"(?:[0-9a-f]{16}|[0-9a-f]{32})\.json")
_CHANGED = "权限请求已变化、过期或已处理，请刷新核对。"
_INVALID = "本机审批收件箱不可用，请核对目录与权限。"
_PAGE, _SCAN = 48, 256
_STATES = ("pending","sent","archived","unconfirmed","expired","native","other")
_BROKEN = (ValueError, OSError, KeyError, TypeError, RecursionError, OverflowError)


def _require(valid):
    if not valid:
        raise ValueError("invalid local hook record")


def _open(stack, root, create):
    path = Path(root).absolute()
    _require(path.parent != path and ".." not in path.parts)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

    def child(parent, name, private):
        if create and private:
            try:
                os.mkdir(name, mode=0o700, dir_fd=parent)
            except FileExistsError:
                pass
        fd = os.open(name, flags, dir_fd=parent)
        stack.callback(os.close, fd)
        info = os.fstat(fd)
        if private:
            _require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700)
        return fd

    folder = child(None, path.anchor, False)
    for part in path.parts[1:-1]:
        folder = child(folder, part, False)
    folder = child(folder, path.name, True)
    dirs = {"root": folder}
    for name in ("pending", "done", "decisions"):
        dirs[name] = child(folder, name, True)
    scope = digest([[st.st_dev, st.st_ino] for st in map(os.fstat,dirs.values())])
    return dirs, scope


@contextmanager
def _inbox(root, *, create=False):
    with ExitStack() as stack:
        try:
            opened = _open(stack, root, create)
        except _BROKEN:
            raise Conflict(_INVALID) from None
        yield opened


def prepare(root):
    """Create only the explicit local inbox. Do not repair or chmod existing paths."""
    with _inbox(root,create=True):
        pass


def _read(folder, name):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except FileNotFoundError:
        return None
    with os.fdopen(fd,"rb") as stream:
        st = os.fstat(fd)
        _require(stat.S_ISREG(st.st_mode) and st.st_uid == os.geteuid() and st.st_nlink == 1
                 and not st.st_mode & 0o022 and 0 < st.st_size <= 65536)
        raw = stream.read(st.st_size+1)
        _require(len(raw)==st.st_size and st.st_ctime_ns==os.fstat(fd).st_ctime_ns)
    data = json.loads(raw.decode("utf8"),object_pairs_hook=unique)
    _require(type(data) is dict)
    encode(data)  # Reject non-finite numbers and ill-formed Unicode even in omitted fields.
    return data


def _event(card, rid):
    agent, kind = card["agent"], card["kind"]
    _require(card["id"]==rid and kind in _KINDS and "decisionFile" not in card)
    _require(all(isinstance(card[k],str) and card[k].strip() for k in ("toolName","sessionId")))
    evidence = card["evidence"]
    if agent in _PLAIN:
        _require(len(rid)==32 and evidence=="live hook PermissionRequest")
        _require(kind=={"ExitPlanMode":"plan","AskUserQuestion":"question"}.get(card["toolName"],"permission"))
    elif agent=="gemini":
        _require(len(rid)==32 and kind=="permission" and evidence=="live gemini BeforeTool hook"
                 and card["toolName"] in {"run_shell_command","write_file","replace"})
    elif agent=="opencode":
        _require(kind=="question" and evidence=="live opencode plugin form.created" or
                 kind=="permission" and evidence in {"live opencode plugin permission.asked",
                                                     "live opencode plugin permission.v2.asked"})
        if card.get("v9")=="deny-only/v1":
            _require(isinstance(card["requestId"],str) and card["requestId"].strip() and
                     re.fullmatch("[0-9a-f]{32}",card["nonce"]) and
                     rid==digest(["opencode",kind,card["sessionId"],card["requestId"]])[:32])
        else:
            _require(len(rid)==16)
    else:
        _require(agent=="opencode-acp" and len(rid)==16 and kind=="permission"
                 and evidence=="live ACP session/request_permission")


def _row(dirs, scope, name, *, audit=False):
    rid = name[:-5]
    pending = _read(dirs["pending"],name)
    done = _read(dirs["done"],name)
    decision = _read(dirs["decisions"],name)
    when = now()
    if pending is not None:
        _require(not any(k in pending for k in ("decision","settledAtMs","nativeUnclear")))
        _event(pending,rid)
    # OpenCode's compact acknowledgment omits original terms. Require our
    # matching decision on disk, including the original event digest and dates.
    compact = done is not None and done.get("agent")=="opencode" and "v9" not in done
    uncertain = done is not None and done.get("nativeUnclear") is True
    if uncertain:
        _require(done.get("agent")=="opencode" and done.get("v9")=="deny-only/v1" and done["decision"] is None)
    if done is not None:
        _require(done["id"]==rid and type(done["settledAtMs"]) is int and 0<done["settledAtMs"]<=when)
        if compact:
            _require(done["evidence"]=="live opencode v2 plugin reply" and done["kind"] in _KINDS)
            card = pending or dict(agent="opencode",kind=done["kind"],createdAtMs=decision["createdAtMs"],
                                  expiresAtMs=decision["expiresAtMs"])
        else:
            card = {k:v for k,v in done.items() if k not in ("decision","settledAtMs","nativeUnclear")}
            _event(card,rid)
        _require(pending is None or compact or digest(card)==digest(pending))
    else:
        _require(pending is not None)
        card = pending
    created, expires = card["createdAtMs"], card["expiresAtMs"]
    agent, kind = card["agent"], card["kind"]
    legacy = agent=="opencode" and card.get("v9")!="deny-only/v1"
    # Earlier plugins recorded creation and expiry using separate clock reads.
    duration = 86401000 if legacy else 86400000
    _require(type(created) is type(expires) is int and 0<created<=when and created<expires<=created+duration)
    if compact:
        _require((agent,kind)==("opencode",done["kind"]))
    source = decision["source"] if compact and pending is None else digest(card)
    _require(isinstance(source,str) and re.fullmatch("[0-9a-f]{64}",source))
    uid = digest(["approval/v1",scope,rid,agent,kind,created,expires,source])
    state = "native"
    if done is not None:
        _require(created<=done["settledAtMs"])
        state = "other"
    elif expires<=when:
        state = "expired"
    elif (kind=="permission" and not legacy and agent!="opencode-acp" and card.get("answerable") is True
          and card.get("questions") is None and card.get("plan") is None):
        state = "pending"
    if decision is not None:
        sent = decision["sentAtMs"]
        _require(type(sent) is int and created<=sent<=when and sent<expires and kind=="permission"
                 and decision==_refusal(uid,source,created,expires,sent))
        if done is None:
            state = "unconfirmed" if expires<=when else "sent"
        elif agent=="opencode" and done["decision"] is None:
            state = "other"  # The native client settled before the plugin.
        else:
            _require(sent<=done["settledAtMs"]<=expires and decision==done["decision"])
            state = "archived"
    elif done is not None:
        _require(done.get("decision") is None)
    if uncertain:
        state = "native"
    if audit:
        # Only the verified decision and its matching plugin receipt have
        # event times. Expiry and a native client taking over are not receipts.
        return dict(id=uid,agent=agent,kind=kind,createdAtMs=created,
                    sentAtMs=decision["sentAtMs"] if decision else None,
                    settledAtMs=done["settledAtMs"] if state=="archived" else None), source
    return dict(id=uid,agent=agent,kind=kind,state=state,createdAtMs=created,expiresAtMs=expires), source


def _refusal(uid, source, created, expires, sent):
    return dict(kind="deny",approver="用户",version=uid,source=source,
                createdAtMs=created,expiresAtMs=expires,sentAtMs=sent)


def _distribution(rows, limited):
    # No decisions, event IDs, titles or file names. Count one current state
    # per validated event, including entries outside the actionable page.
    agents = {}
    next_expiry = None
    for row,_,_ in rows:
        agent,state = row["agent"],row["state"]
        if agent not in agents:
            agents[agent] = dict.fromkeys(_STATES,0)
        agents[agent][state] += 1
        if state in ("pending","sent"):
            expires = row["expiresAtMs"]
            next_expiry = expires if next_expiry is None else min(next_expiry,expires)
    return dict(total=len(rows),pending=sum(r["pending"] for r in agents.values()),scanLimited=limited,
                nextExpiry=next_expiry,agents=[dict(agent=k,**agents[k]) for k in sorted(agents)])


def _scan(dirs, scope, *, audit=False, breakdown=None):
    rows, names, truncated, incomplete = [], set(), False, False
    uncertain = False
    # A decision without either the source or a receipt is incomplete, not a
    # successful acknowledgment (the OpenCode plugin can exit between writes).
    for folder in ("pending","done","decisions"):
        with os.scandir(dirs[folder]) as entries:
            for i, entry in enumerate(entries):
                if i>=_SCAN:
                    truncated = True
                    uncertain |= folder=="pending"
                    break
                name = entry.name
                if not _NAME.fullmatch(name):
                    incomplete = True
                elif name not in names:
                    names.add(name)
                    try:
                        row, source = _row(dirs,scope,name,audit=audit)
                        rows.append((row,name,source))
                    except _BROKEN:
                        incomplete = True
    if audit:
        # The timeline handles its own pagination. A card leaving the actionable
        # first page must not remove its earlier events from the timeline.
        return rows, truncated, incomplete
    # The UI exposes provider and second, never session IDs or commands.
    # When two live cards look identical, only the native client can tell.
    def group(row):
        return row["agent"], row["createdAtMs"]//1000
    groups = Counter(group(r) for r,_,_ in rows if r["kind"]=="permission" and r["state"] in ("pending","native"))
    for row,_,_ in rows:
        if row["state"]=="pending" and (uncertain or groups[group(row)]>1):
            row["state"] = "native"
    if breakdown is not None:
        breakdown.update(_distribution(rows,truncated))
    rows.sort(key=lambda x:(x[0]["state"]!="pending",-x[0]["createdAtMs"],x[0]["id"]))
    return rows[:_PAGE], truncated or len(rows)>_PAGE, incomplete


def view(root,verify,*,audit=False):
    verify()
    if root is None:
        return dict(rows=[],truncated=False,incomplete=False)
    with _inbox(root) as (dirs,scope):
        breakdown = None if audit else {}
        try:
            rows, truncated, incomplete = _scan(dirs,scope,audit=audit,breakdown=breakdown)
        except OSError:
            raise Conflict(_INVALID) from None
        verify()
        with _inbox(root) as (_,binding):
            if binding != scope:
                raise Conflict(_CHANGED)
        result = dict(rows=[r for r,_,_ in rows],truncated=truncated,incomplete=incomplete)
        if breakdown is not None:
            result["breakdown"] = breakdown
        return result


@contextmanager
def _publish(root, dirs, scope, item):
    row, name, source = item
    target = dirs["decisions"]
    tmp = "."+secrets.token_hex(16)+".tmp"
    fd = os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=target)
    try:
        with os.fdopen(fd,"wb") as stream:
            decision = _refusal(row["id"],source,row["createdAtMs"],row["expiresAtMs"],now())
            stream.write(encode(decision))
            stream.flush()
            os.fsync(fd)
        yield  # The caller checks current authority before publication.
        with _inbox(root) as (current,binding):
            _require(scope==binding and item in _scan(current,binding)[0])
            _require(_row(current,binding,name)==(row,source))
            _require(_read(target,tmp)==decision)
            _require(row["createdAtMs"]<=decision["sentAtMs"]<=now()<row["expiresAtMs"])
            # Hard-link publication is atomic and never replaces a prior answer.
            os.link(tmp,name,src_dir_fd=target,dst_dir_fd=target,follow_symlinks=False)
    finally:
        os.unlink(tmp,dir_fd=target)
    os.fsync(target)


def deny(root,body,verify):
    verify()
    if (root is None or type(body) is not dict or set(body)!={"id","choice"} or body["choice"]!="deny"
            or not isinstance(body["id"],str) or not re.fullmatch("[0-9a-f]{64}",body["id"])):
        raise Conflict(_CHANGED)
    with _inbox(root) as (dirs,scope):
        verifying = False
        try:
            rows, _, _ = _scan(dirs,scope)
            item = next((item for item in rows if item[0]["id"]==body["id"]),None)
            _require(item and item[0]["state"]=="pending")
            with _publish(root,dirs,scope,item):
                verifying = True
                verify()
                verifying = False
        except _BROKEN:
            if verifying:
                raise
            raise Conflict(_CHANGED) from None
    return view(root,verify)

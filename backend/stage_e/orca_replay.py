"""Offline, owner-pinned Orca mobile events. A read never moves the bookmark."""
from base64 import b64decode, b64encode
from hashlib import sha256
from json import loads
import re
from secrets import token_hex

from batch2_protocol import Refusal, digest
from .dialogue_store import check, encode, now
from .legacy_source import _document, read_snapshot, source_directory

NAME = "orca-replay.json"
LIMIT = 256*1024
RETAINED = 200
_PAGE = 20
_STATES = ("queued","running","waiting","paused","failed","completed","cancelled")
_TASK = ("goal_created","goal_enrolled","task_created","task_updated","task_state")
_ATTENTION = ("failed","question","approval","takeover","reply")
_INVALID = "事件副本不完整、已过期或与指定摘要不符，请重新核对来源。"
_STALE = "副本或阅读位置已有变化，请刷新后核对。"


def _count(n):
    return type(n) is int and 0 <= n < 2**53-1


def _hash(tag):
    return isinstance(tag,str) and re.fullmatch("[a-f0-9]{64}",tag)


def validate(data, at):
    """Closed interchange shape. Never return arbitrary imported metadata."""
    check(isinstance(data,dict) and set(data)=={"schema","stream","at","expires","latest","floor",
          "items","goal","steps","state","revision","open"} and data["schema"]=="orca-replay/v1", _INVALID)
    check(_hash(data["stream"]) and _hash(data["goal"]) and
          all(_count(data[k]) for k in ("at","expires","latest","floor","revision","open")) and
          0 < data["at"] <= at < data["expires"] <= 8640000000000000
          and data["state"] in _STATES and data["revision"]>0, _INVALID)
    steps,items=data["steps"],data["items"]
    check(isinstance(steps,list) and len(steps)<=1000 and all(_hash(s) for s in steps)
          and len(set(steps+[data["goal"]]))==len(steps)+1 and isinstance(items,list)
          and len(items)==data["latest"]-data["floor"]<=RETAINED, _INVALID)
    for n, event in enumerate(items, data["floor"]+1):
        check(isinstance(event,dict) and _count(event.get("seq")) and event["seq"]==n and
              _count(event.get("at")) and 0<event["at"]<=8640000000000000 and _hash(event.get("taskId")), _INVALID)
        base = {"at","seq","kind","taskId"}
        kind = event.get("kind")
        if kind in _TASK:
            fields=base|{"state","revision"}
            if kind=="task_state":
                fields |= {"stateFrom","stateTo"}
                check(event.get("stateFrom") in _STATES and event.get("stateTo")==event.get("state")
                      and event["stateFrom"]!=event["stateTo"], _INVALID)
            check(set(event)==fields and event["state"] in _STATES and _count(event["revision"])
                  and event["revision"]>0, _INVALID)
            if kind in ("goal_created","goal_enrolled"):
                check(event["taskId"]==data["goal"],_INVALID)
        else:
            check(kind in ("attention_opened","attention_closed") and
                  set(event)==base|{"attentionId","attentionType","attentionState"} and _hash(event["attentionId"])
                  and event["attentionType"] in _ATTENTION and (event["attentionState"]=="open"
                  if kind=="attention_opened" else event["attentionState"] in ("resolved","dismissed","cancelled")), _INVALID)


def _read(root,pin,book):
    try:
        check(_hash(pin),_INVALID)
        info=source_directory(root).stat()
        data=read_snapshot(root,NAME,limit=LIMIT,sha256=pin)
        validate(data,now())
        scope=digest(["mobile-replay-v1",book.binding,info.st_dev,info.st_ino,data["stream"]])
        return data,scope
    except (OSError,TypeError,ValueError,KeyError,RecursionError):
        check(False,_INVALID)


def _position(db,scope):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='orca_replay_bookmarks'").fetchone():
        return None,False
    previous=db.execute("SELECT scope FROM orca_replay_bookmarks ORDER BY n DESC LIMIT 1").fetchone()
    row=db.execute("SELECT body FROM orca_replay_bookmarks WHERE scope=?", (scope,)).fetchone()
    return loads(row[0]) if row else None, bool(previous and previous[0]!=scope)


def _status(data,saved):
    if not saved:
        return "first"
    if saved["latest"]>data["latest"] or saved["at"]>data["at"]:
        return "older"
    # Compare all overlapping event hashes, including previously displayed
    # but unconfirmed items. A fork cannot silently inherit the bookmark.
    for item in data["items"]:
        i=item["seq"]-saved["floor"]-1
        if 0<=i<len(saved["anchors"]) and digest(item)!=saved["anchors"][i]:
            return "changed"
    if saved["cursor"]<data["floor"]:
        return "gap"
    return "current" if saved["cursor"]==data["latest"] else "pending"


def _save(db,scope,data,through,operation,request):
    # No event bodies, credentials, enrollment token, or source paths here.
    db.execute("""CREATE TABLE IF NOT EXISTS orca_replay_bookmarks (
        n INTEGER PRIMARY KEY,scope TEXT UNIQUE NOT NULL,body TEXT NOT NULL)""")
    position=dict(cursor=through,operation=operation,request=request,at=data["at"],floor=data["floor"],
                  latest=data["latest"],anchors=[digest(item) for item in data["items"]])
    db.execute("""INSERT INTO orca_replay_bookmarks(scope,body) VALUES(?,?)
        ON CONFLICT(scope) DO UPDATE SET n=excluded.n,body=excluded.body""",(scope,encode(position)))


def _page(data,scope,pin,saved,switched,after=None,*,stamp=None):
    state=_status(data,saved)
    floor,latest=data["floor"],data["latest"]
    cursor=saved["cursor"] if saved else None
    history=after is not None
    if history:
        check(_count(after) and floor<=after<=latest,_STALE)
    else:
        after=cursor if state=="pending" else latest
    items=data["items"][after-floor:after-floor+_PAGE]
    through=items[-1]["seq"] if items else after
    result=dict(snapshot=pin,source=scope[:12],switched=switched,state=state,history=history,position=cursor,
                origin=saved["operation"] if saved else None,after=after,through=through,more=through<latest,items=items,
                resetRequired=state in ("gap","older","changed"),**{key:data[key] for key in
                    ("at","expires","goal","revision","open","steps","floor","latest")},goalState=data["state"])
    # Bind confirmations to the precise page seen and the same owner/goal.
    if not history and state in ("first","pending","gap"):
        result["proof"]=digest(["confirm-page",scope,pin,saved,after,through,stamp])
    return result


def _project(db,data,scope,pin,body,*,stamp=None):
    saved,switched=_position(db,scope)
    op=body.get("op")
    if op=="history":
        check(set(body)=={"op","snapshot","after"} and body["snapshot"]==pin and _count(body["after"]),_STALE)
        return _page(data,scope,pin,saved,switched,body["after"])
    page=_page(data,scope,pin,saved,switched,stamp=stamp)
    if not body:
        return page
    check(set(body)=={"op","snapshot","proof","through"} and body["snapshot"]==pin and
          _hash(body["proof"]) and _count(body["through"]) and op in ("start","baseline","seen"), _STALE)
    request=digest(body)
    if saved and saved["request"]==request:
        return page  # Lost acknowledgement; never advance twice.
    check(body["proof"]==page.get("proof"),_STALE)
    through=body["through"]
    if op=="seen":
        check(page["state"]=="pending" and page["after"]<through<=page["through"],_STALE)
    else:
        check(page["state"] in ("first","gap"),_STALE)
        check(through==(data["floor"] if op=="start" else data["latest"]),_STALE)
    _save(db,scope,data,through,op,request)
    return _page(data,scope,pin,*_position(db,scope),stamp=stamp)


def _decode(copy):
    """A selected file is sent with each request, never mounted or cached."""
    try:
        check(type(copy) is dict and set(copy)=={"name","size","snapshot","data"}
              and copy["name"]==NAME, _INVALID)
        pin,size,encoded=copy["snapshot"],copy["size"],copy["data"]
        check(_hash(pin) and _count(size) and 0<size<=LIMIT and type(encoded) is str
              and len(encoded)==4*((size+2)//3), _INVALID)
        raw=b64decode(encoded,validate=True)
        check(len(raw)==size and b64encode(raw).decode()==encoded and sha256(raw).hexdigest()==pin, _INVALID)
        data=_document(raw)
        validate(data,now())
        return data,pin
    except (KeyError,ValueError,TypeError,RecursionError,OverflowError):
        check(False,_INVALID)


def _viewer(service):
    from .snapshot_selection import _owner
    host,wb,book,binding=_owner(service)
    check(getattr(wb,"orca_replay_sha256",None) is None,_STALE)
    return digest(["mobile-viewer",id(host),id(wb),id(book),binding,wb.session])


def _selected(service,book,body,result):
    """Under service.lock, invalidate late actions even on reselecting identical bytes."""
    viewer=_viewer(service)
    receipt=getattr(service,"_replay_receipt",None)
    if not receipt or receipt[0]!=viewer:
        service._replay_receipt=receipt=(viewer,token_hex(32),None)
    _,stamp,current=receipt
    if not body:
        return dict(result,stamp=stamp)
    check(body.get("stamp")==stamp,_STALE)
    op=body.get("op")
    if op=="disconnect":
        check(set(body)=={"op","stamp"} and current is not None,_STALE)
        stamp=token_hex(32)
        service._replay_receipt=(viewer,stamp,None)
        return dict(result,stamp=stamp)
    request={k:v for k,v in body.items() if k not in ("copy","stamp")}
    data,pin=_decode(body.get("copy"))
    if op=="select":
        check(request=={"op":"select"},_STALE)
        request={}
        stamp=token_hex(32)
    else:
        check(current==pin,_STALE)
    # The delivery medium can change. Persist the bookmark for this owner
    # and original enrolled goal, independently of launcher-bound directories.
    scope=digest(["mobile-copy-v1",book.binding,data["stream"],data["goal"]])
    with book._db(write=op in ("start","baseline","seen")) as db:
        page=_project(db,data,scope,pin,request,stamp=stamp)
        check(viewer==_viewer(service) and now()<data["expires"],_STALE)
    if op=="select":
        service._replay_receipt=(viewer,stamp,pin)
    return dict(result,connected=True,mode="copy",stamp=stamp,**page)


def handle(service,body):
    host=service.host
    if getattr(host,"personal_space",False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    check(isinstance(body,dict),_STALE)
    result=dict(version=1,actionAllowed=False,connected=False)
    with service.lock:
        book=service.check()
        wb=host.workbench
        root=getattr(wb,"legacy_source",None)
        pin=getattr(wb,"orca_replay_sha256",None)
        if pin is None:
            return _selected(service,book,body,result)
        check(root is not None,_INVALID)
        data,scope=_read(root,pin,book)
        write=body.get("op") in ("start","baseline","seen")
        with book._db(write=write) as db:
            page=_project(db,data,scope,pin,body)
            if write:
                check(_read(root,pin,book)==(data,scope),_STALE)
            service.check()
            check(host.workbench is wb and getattr(host,"personal_space",False) is True and
                  root==wb.legacy_source and pin==wb.orca_replay_sha256 and now()<data["expires"],_STALE)
        service.check()
        return dict(result,connected=True,**page)

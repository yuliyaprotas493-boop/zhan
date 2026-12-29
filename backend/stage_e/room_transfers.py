"""Owner-operated inboxes inside one authorized room. Never dispatch a model or open a client path."""
from base64 import b64decode, b64encode
from binascii import Error as EncodingError
from hashlib import sha256
from json import loads
import re
from uuid import uuid4

from batch2_protocol import Refusal, digest
from . import dialogue_store as store
from .dialogue_store import check, encode, identifier, now

_MAX = 512 * 1024
_SPACE = 32 * 1024 * 1024
_PAGE = 16
_TEXT = {"txt", "md", "markdown", "csv"}
_MAGIC = {"pdf": b"%PDF-", "png": b"\x89PNG\r\n\x1a\n", "jpg": b"\xff\xd8\xff", "jpeg": b"\xff\xd8\xff"}
_PRIVATE = re.compile(r"private[ _-]?key|api[ _-]?key|access[ _-]?key|password|passwd|credential|secret|token|"
                      r"id_rsa|id_ed25519|\.env\b|私钥|密钥|密码|口令|凭据|令牌", re.I)
_MISSING = "找不到本话题中的原始收件记录。"
_CHANGED = "文件或回执校验失败，未提供文件。"


def _setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS room_files (
        id TEXT PRIMARY KEY,room TEXT NOT NULL,turn INTEGER NOT NULL,binding TEXT NOT NULL,
        manifest TEXT NOT NULL,seal TEXT NOT NULL,content BLOB NOT NULL,UNIQUE(room,turn))""")
    db.execute("""CREATE TABLE IF NOT EXISTS room_inbox (
        file TEXT NOT NULL,actor TEXT NOT NULL,proof TEXT NOT NULL,verified INTEGER,
        PRIMARY KEY(file,actor))""")


def _installed(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='room_files'").fetchone()


def annotate(db, room, turns):
    """Only server-linked notes get a file action. No payload, filenames or recipient list in history."""
    if not turns or not _installed(db):
        return
    visible = {t["id"]: t for t in turns if t["mode"] == "note"}
    if not visible:
        return
    marks = ",".join("?" for _ in visible)
    for key, in db.execute(f"SELECT id FROM room_files WHERE room=? AND id IN ({marks})", (room,*visible)):
        visible[key]["transfer"] = True


def _decode(file):
    check(isinstance(file,dict) and set(file)=={"name","size","sha256","bytes"})
    name, size, raw = file["name"], file["size"], file["bytes"]
    check(isinstance(name,str) and name.strip()==name and 1<=len(name)<=120 and name.isprintable()
          and not name.startswith(".") and not re.search(r'[/\\:*?"<>|]',name) and not _PRIVATE.search(name)
          and len(name.encode())<=240, "请避开隐藏文件、凭据、路径或过长的文件名。")
    ext = name.rpartition(".")[2].lower()
    check("." in name and (ext in _TEXT or ext in _MAGIC), "请选择文本、Markdown、CSV、PNG、JPEG 或 PDF。")
    limit = _MAX//2 if ext in _TEXT else _MAX
    check(type(size) is int and 0<size<=limit and isinstance(raw,str) and len(raw)==4*((size+2)//3),
          "文件为空、过大或不完整。")
    try:
        content = b64decode(raw,validate=True)
    except (ValueError,EncodingError):
        raise store.Conflict("文件编码不完整。") from None
    check(len(content)==size and b64encode(content).decode()==raw and sha256(content).hexdigest()==file["sha256"],
          "文件内容与发送前的校验值不符。")
    if ext in _TEXT:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeError:
            raise store.Conflict("请先另存为 UTF-8 文本。") from None
        lines = re.split(r"\r\n?|\n",text,maxsplit=2000)
        check(len(lines)<=2000 and all(len(line)<=4096 for line in lines)
              and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]",text),
              "请使用不超过 2000 行、每行不超过 4096 字的普通文本。")
        check(not re.search(r"""-----BEGIN [\w ]*PRIVATE KEY-----|["']?(?:password|api[_-]?key|access[_-]?token|secret)["']?\s*[:=]\s*\S+""",
                            text,re.I), "文件可能包含凭据，未发送。")
    else:
        check(content.startswith(_MAGIC[ext]),"文件内容与扩展名不符。")
    return name,content


def _member(profiles, actor, people):
    check(isinstance(actor,str) and actor in people and profiles.get(actor,{}).get("status") in ("active","candidate"),
          "只能使用本话题中仍可咨询的原成员收件箱。")
    return profiles[actor]["name"]


def _receipt(db,room,key):
    check(identifier(key))
    record = db.execute("""SELECT f.manifest,f.seal,t.turn,t.at FROM room_files f JOIN dialogue_turns t
        ON t.id=f.id AND t.room=f.room AND t.turn=f.turn AND t.mode='note' WHERE f.room=? AND f.id=?""",
        (room,key)).fetchone()
    check(record,_MISSING)
    data = loads(record[0])
    check(digest([room,key,data])==record[1],_CHANGED)
    verified = dict(db.execute("SELECT actor,verified FROM room_inbox WHERE file=?", (key,)))
    check(set(verified)=={p["actor"] for p in data["recipients"]},_CHANGED)
    for person in data["recipients"]:
        person["verified"] = verified[person["actor"]]
    return dict(data,id=key,turn=record[2],at=record[3])


def _inbox(db,room,people,profiles,source):
    key, actor = source["id"], source["actor"]
    _member(profiles,actor,people)
    receipt = _receipt(db,room,key)
    check(source["sha256"]==receipt["sha256"],_CHANGED)
    person = next((p for p in receipt["recipients"] if p["actor"]==actor),None)
    check(person,_MISSING)
    content, proof = db.execute("""SELECT f.content,i.proof FROM room_files f JOIN room_inbox i
        ON f.id=i.file WHERE f.room=? AND f.id=? AND i.actor=?""",(room,key,actor)).fetchone()
    check(len(content)==receipt["size"] and sha256(content).hexdigest()==receipt["sha256"],_CHANGED)
    return receipt,content,proof,person


def _send(db, service, body, profiles, members):
    fields = {"room","op","requestId","session","revision","kind","title","people","to"}
    check(set(body) in (fields|{"file"}, fields|{"source"}) and identifier(body["requestId"]))
    room,key = body["room"],body["requestId"]
    people, targets = body["people"],body["to"]
    store.room_spec(people,body["kind"],body["title"])
    check(isinstance(targets,list) and 1<=len(targets)<=len(people) and all(isinstance(p,str) for p in targets)
          and len(set(targets))==len(targets),"请选择收件成员。")
    check(members is None or members==people,"话题成员已变化，请重新核对。")
    recipients = [dict(actor=p,name=_member(profiles,p,people)) for p in targets]
    via = None
    if "source" in body:
        source = body["source"]
        check(isinstance(source,dict) and set(source)=={"id","actor","sha256"} and source["actor"] not in targets)
        original,content,_,person = _inbox(db,room,people,profiles,source)
        name = original["name"]
        via = dict(id=source["id"],actor=person["actor"],name=person["name"])
    else:
        name,content = _decode(body["file"])
    check(identifier(body["session"]) and type(body["revision"]) is int)
    binding = digest(body)
    prior = db.execute("SELECT binding FROM room_files WHERE id=?",(key,)).fetchone()
    if prior:
        check(prior[0]==binding,"这次发送与原回执不符。")
        return _receipt(db,room,key)
    check(body["session"]==service.revision,"空间连接已更新，请刷新后重新核对。")
    check(not db.execute("SELECT 1 FROM dialogue_turns WHERE id=?",(key,)).fetchone(),"该请求已用于另一条消息。")
    total,used = db.execute("SELECT count(*),coalesce(sum(length(content)),0) FROM room_files").fetchone()
    check(total<512 and used+len(content)<=_SPACE, "本空间文件已达保留上限，未发送。")
    # A private note anchors the receipt to the real conversation, but never enters model context.
    note = {k:body[k] for k in ("room","requestId","revision","kind","title","people")}
    note.update(mode="note",to=None,quote=None,text="同区文件已存入本话题的收件箱。" if not via else "我在本话题内转交了一份同区文件。")
    check(not store.append(db,note,profiles,{},None))
    data = dict(name=name,size=len(content),sha256=sha256(content).hexdigest(),recipients=recipients,source=via)
    db.execute("INSERT INTO room_files VALUES(?,?,?,?,?,?,?)",
               (key,room,body["revision"]+1,binding,encode(data),digest([room,key,data]),content))
    db.executemany("INSERT INTO room_inbox VALUES(?,?,?,NULL)",[(key,p,str(uuid4())) for p in targets])
    return _receipt(db,room,key)


def _list(db, room, body):
    check(set(body)<={"room","op","before","focus"})
    before = body.get("before",2**53-1)
    check(type(before) is int and 0<before<2**53)
    if "focus" in body:
        check(identifier(body["focus"]))
    if not _installed(db):
        return dict(rows=[],next=None)
    keys = db.execute("SELECT id,turn FROM room_files WHERE room=? AND turn<? ORDER BY turn DESC LIMIT ?",
                      (room,before,_PAGE+1)).fetchall()
    result = dict(rows=[_receipt(db,room,key) for key,_ in keys[:_PAGE]],
                  next=keys[_PAGE-1][1] if len(keys)>_PAGE else None)
    if "focus" in body:
        result["focus"] = _receipt(db,room,body["focus"])
    return result


def handle(service,body):
    if getattr(service.host,"personal_space",False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    check(isinstance(body,dict) and identifier(body.get("room")))
    room,op = body["room"],body.get("op")
    check(op in ("list","send","resolve","fetch","confirm"))
    with service.lock:
        book = service.check()
        profiles = service.profiles() if op in ("send","fetch","confirm") else {}
        with book._db(write=op in ("send","resolve","confirm")) as db:
            row = db.execute("""SELECT r.people,r.revision,l.archived,w.goal FROM dialogue_rooms r
                LEFT JOIN dialogue_labels l ON l.room=r.id LEFT JOIN dialogue_links w ON w.room=r.id
                WHERE r.id=?""",(room,)).fetchone()
            members,rev,archived = (loads(row[0]),row[1],bool(row[2])) if row else (None,0,False)
            check(not row or row[3] is None,"不能将工程话题作为收件箱。")
            if op=="list":
                result = _list(db,room,body)
            elif op=="resolve":
                check(set(body)=={"room","op","id"} and identifier(body["id"]))
                key = body["id"]
                saved = _installed(db) and db.execute("SELECT room FROM room_files WHERE id=?",(key,)).fetchone()
                if saved:
                    check(saved==(room,),_MISSING)
                    result = dict(receipt=_receipt(db,room,key))
                else:
                    check(not db.execute("SELECT 1 FROM dialogue_turns WHERE id=?",(key,)).fetchone(),_MISSING)
                    # Close the race with a delayed send before authorizing a new attempt.
                    db.execute("INSERT OR IGNORE INTO dialogue_void VALUES(?)",(key,))
                    result = dict(receipt=None)
            elif op=="send":
                _setup(db)
                receipt = _send(db,service,body,profiles,members)
                rev = max(rev,receipt["turn"])
                result = dict(receipt=receipt)
            else:
                fields = {"room","op","id","actor","sha256"}
                check(set(body)==(fields if op=="fetch" else fields|{"proof"}) and members and _installed(db),_MISSING)
                check(not archived,"请先恢复话题后再取回文件。")
                receipt,content,proof,person = _inbox(db,room,members,profiles,body)
                if op=="fetch":
                    result = dict(receipt=receipt,actor=person["actor"],bytes=b64encode(content).decode(),proof=proof)
                else:
                    check(body["proof"]==proof,_MISSING)
                    db.execute("UPDATE room_inbox SET verified=coalesce(verified,?) WHERE file=? AND actor=?",
                               (now(),body["id"],body["actor"]))
                    result = dict(receipt=_receipt(db,room,body["id"]))
            if profiles:
                current = service.profiles()
                for p in (body["to"] if op=="send" else [body["actor"]]):
                    check(current.get(p)==profiles.get(p),"成员已有变化，请重新核对。")
                if op=="send" and "source" in body:
                    p = body["source"]["actor"]
                    check(current.get(p)==profiles.get(p),"转交人已有变化，请重新核对。")
            service.check()
        service.check()
        return dict(version=1,actionAllowed=False,room=room,revision=rev,archived=archived,
                    session=service.revision,**result)

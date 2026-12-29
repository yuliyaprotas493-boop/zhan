"""Metadata-only personal audit. Existing journals stay authoritative.

Only connection approvals and schedule edits lacked a durable history. Write
those in the original owner transaction; never reconstruct them on a read.
"""
from json import loads
import re
import sqlite3

from batch2_protocol import Refusal
from .dialogue_store import check, identifier, now

_LIMIT = 24
_END = 2**53-1
_ACTOR = re.compile(r"mem_[0-9a-f]{24}(?:[0-9a-f]{8})?")
_TYPES = ("work", "handoff", "authorization", "context", "channel", "memory", "routine", "incident")
_ROUTINE = {"lead":"负责人清单", "todos":"待办清单", "review":"待核实回复"}
_RULE = {"save":"保存例程设置", "enable":"启用例程", "pause":"暂停例程"}
_MODE = {"ask":"指定成员回答", "named":"点名多人回答", "relay":"安排群内接力", "brief":"安排分工汇总", "each":"请成员分别回答"}
_STATUS = {"answered":"收到完整回复", "cancelled":"取消了排队中的回复", "unknown":"回复中断，结果未确认"}
_DECISION = {"checked":"本人已查明。", "stopped":"已知停止。", "no_retry":"无需重试。"}
_FIELD = {"instruction":"常驻指令", "answerDepth":"回答深度", "note":"成员私有笔记",
          "SOUL.md":"席位职责资料", "MEMORY.md":"席位记忆资料", "lesson":"本人核对的成员经验"}
_CONTEXT = {"policy":"调整压缩设置", "automatic":"自动压缩上下文", "manual":"手动整理上下文",
            "withdraw":"撤回上下文摘录", "approve":"批准压缩上下文", "reject":"本轮拒绝压缩"}
_CHANNEL = {"approval":"审批申请", "question":"提问", "failed":"失败任务", "takeover":"接管申请",
            "compression":"压缩申请", "reply":"回复"}
_CHOICE = {"approve":"同意", "reject":"拒绝", "delegate":"委托处置", "resume":"恢复", "reassign":"改派",
           "cancel":"取消", "answer":"答复", "compress":"同意压缩", "skip":"跳过", "read":"标记已阅"}
_MEMORY = {"choose":"记录选择", "clear":"清除选择", "outcome":"记录本人反馈", "remember":"记住一条经验",
           "forget":"取消经验提醒", "withdraw":"撤回讨论", "revise":"修改讨论方向"}


def _setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS member_audit_log (
        n INTEGER PRIMARY KEY, at INTEGER NOT NULL, actor TEXT, kind TEXT NOT NULL,
        action TEXT NOT NULL, value INTEGER NOT NULL, threads INTEGER, used INTEGER, reserved INTEGER)""")


def _number(value):
    check(type(value) is int and 0 <= value < _END)
    return value


def record_connection(db, limit, threads, used, reserved):
    """Record the owner's grant decision, not a claim that a model ran."""
    _setup(db)
    db.execute("""INSERT INTO member_audit_log(at,kind,action,value,threads,used,reserved)
                  VALUES(?,'connection',?,?,?,?,?)""",
               (now(), "allow" if limit else "stop", _number(limit), _number(threads), _number(used), _number(reserved)))


def record_routine(db, actor, kind, action, revision, at):
    check(kind in _ROUTINE and action in _RULE and _ACTOR.fullmatch(actor))
    _setup(db)
    db.execute("INSERT INTO member_audit_log(at,actor,kind,action,value) VALUES(?,?,?,?,?)",
               (_number(at),actor,kind,action,_number(revision)))


def _entry(kind, title, detail="", *, by="owner", source="journal", actor=None, others=(),
           room=None, turn=None, topic=None):
    members = list(dict.fromkeys(x for x in others if x and x!=actor))
    check(all(_ACTOR.fullmatch(x) for x in members) and (actor is None or _ACTOR.fullmatch(actor)))
    check(room is None or identifier(room))
    check(turn is None or (room and _number(turn)>0))
    check(topic is None or re.fullmatch(r"d-[0-9a-f]{24}",topic))
    return dict(kind=kind, title=title, detail=detail, by=by, source=source, actor=actor, others=members,
                room=room, turn=turn, topic=topic)


def _setting(actor,kind,action,value,threads,used,reserved):
    n = _number(value)
    if kind=="connection":
        check(action in ("allow","stop"))
        change = f"累计上限 {n} 次，{_number(threads)} 线程。" if n else ""
        return _entry("authorization", "授权本机模型回复" if n else "停止本机模型回复授权",
                      change+f"当时已用 {_number(used)} 次，预留 {_number(reserved)} 次。")
    return _entry("routine",_RULE[action],f"{_ROUTINE[kind]}，设置版本 {n}。",actor=actor)


def _board(room,n,kind,person,prior,empty,done,turn):
    label = f"话题记录第 {_number(n)} 条。"
    if kind=="memory":
        return _entry("memory","清空话题约定" if empty else "更新话题约定",label,room=room)
    if kind=="lead":
        return _entry("handoff","交接话题负责人",label,room=room,actor=person,others=[prior])
    title = {"todo":"登记待办", "edit":"改派待办" if prior!=person else "修改待办",
             "done":"完成待办" if done else "重新打开待办"}[kind]
    return _entry("work",title,label,room=room,turn=turn,actor=person,others=[prior])


def _compression(room,n,op,threshold,auto,turn,actor):
    setting = "自动压缩" if auto else "先问我"
    return _entry("context",_CONTEXT[op],f"整理记录第 {_number(n)} 条。提醒线 {_number(threshold)}%，{setting}。",
                  by="system" if op=="automatic" else "owner",actor=actor,room=room,turn=turn)


def _incident(room,turn,revision,people,mode,actor,profile,status,decision):
    # Resolve the original participant, never today's seat holder or lead.
    members = loads(people)
    check(type(members) is list and actor in members and loads(profile)["id"]==actor)
    check(mode in _MODE and 0<_number(turn)<=_number(revision))
    check(decision in ("no_retry","checked" if status=="unknown" else "stopped"))
    title = {"unknown":"处置中断回复", "cancelled":"处置已取消的回复"}[status]
    return _entry("incident",title,_DECISION[decision],actor=actor,room=room,turn=turn)


def _preferences(db):
    # Seat documents use hashed scopes, not roster IDs. Resolve only against
    # actual room membership; neither document text nor private paths leave here.
    scopes = {}
    if db.execute("SELECT 1 FROM member_preferences WHERE actor LIKE 'doc:%' LIMIT 1").fetchone():
        from .seat_documents import _scope
        for room, people in db.execute("SELECT id,people FROM dialogue_rooms WHERE kind IN ('group','swarm')"):
            for actor in loads(people):
                for field in ("SOUL.md","MEMORY.md"):
                    scopes[_scope(room,actor,field)] = (room,actor,field)

    if db.execute("SELECT 1 FROM member_preferences WHERE actor LIKE 'lesson:%' LIMIT 1").fetchone():
        from .member_lessons import _scope as lesson_scope
        # A rating may later be cleared. Resolve the author from the original reply.
        for room,turn,actor in db.execute("""SELECT t.room,t.id,w.actor FROM dialogue_work w
                                            JOIN dialogue_turns t ON w.turn=t.id WHERE w.status='answered'"""):
            scopes[lesson_scope(room,turn,actor)] = (room,actor,"lesson")

    def event(actor,n,author,field,empty,restore,previous):
        check(author=="owner")
        room = None
        if field in ("SOUL.md","MEMORY.md","lesson"):
            room,actor,matched = scopes[actor]
            check(matched==field)
        title = "清空" if empty else "更新" if previous else "首次保存"
        label = f"从版本 {_number(previous)} 改为版本 {_number(n)}。" if previous else f"版本 {_number(n)}。"
        if restore:
            title = "恢复"
            label += f"内容取自版本 {_number(restore)}。"
        return _entry("memory",title+_FIELD[field],label,actor=actor,room=room)
    return event


class _Page:
    def __init__(self, db, body):
        self.db = db
        self.tables = {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.entries = []
        self.partial = False
        self.kind, self.actor = body.get("kind"), body.get("actor")
        start, end = body.get("start",0),body.get("end",_END)
        check(type(start) is type(end) is int and 0<=start<end<=_END)
        check(self.kind is None or self.kind in _TYPES)
        check(self.actor is None or isinstance(self.actor,str) and _ACTOR.fullmatch(self.actor))
        before = body.get("before",[_END,99,_END])
        check(type(before) is list and len(before)==3 and all(type(n) is int and 0<n<=_END for n in before))
        self.params = dict(start=start,end=end,cut=before[0],rank=before[1],seq=before[2],person=self.actor)

    def collect(self, rank, tables, kinds, sql, render, **params):
        if (self.kind and self.kind not in kinds) or not set(tables.split()) <= self.tables:
            return
        # The source rank and source primary key give a strict tie-breaker
        # across independent tables, including simultaneous jobs in a group.
        sql = f"""SELECT * FROM ({sql}) WHERE stamp>=:start AND stamp<:end
            AND (stamp,:source,seq)<(:cut,:rank,:seq) ORDER BY stamp DESC,seq DESC"""
        count = 0
        try:
            for at, seq, *args in self.db.execute(sql,dict(self.params,source=rank,**params)):
                try:
                    check(_number(at)>0 and _number(seq)>0)
                    entry = render(*args)
                    if not entry or self.kind and self.kind!=entry["kind"]:
                        continue
                    if self.actor and self.actor not in [entry["actor"],*entry["others"]]:
                        continue
                    self.entries.append(dict(entry,at=at,cursor=[at,rank,seq]))
                    count += 1
                    if count>_LIMIT:
                        break
                except (ValueError,KeyError,IndexError,TypeError):
                    self.partial = True
        except sqlite3.Error:
            self.partial = True

    def work(self):
        self.collect(1,"dialogue_work dialogue_turns",("work",),"""
            SELECT t.at stamp,w.job seq,t.mode,w.actor,t.room,t.turn FROM dialogue_work w
            JOIN dialogue_turns t ON t.id=w.turn WHERE :person IS NULL OR w.actor=:person""",
            lambda mode,actor,room,turn:_entry("work",_MODE[mode],"按发起时间记录，回复结果另列。",
                                               actor=actor,room=room,turn=turn))
        self.collect(2,"dialogue_work dialogue_turns",("work",),"""
            SELECT w.finished stamp,w.job seq,w.status,w.actor,t.room,t.turn FROM dialogue_work w
            JOIN dialogue_turns t ON t.id=w.turn WHERE w.finished IS NOT NULL AND (:person IS NULL OR w.actor=:person)""",
            lambda state,actor,room,turn:_entry("work",_STATUS[state],actor=actor,room=room,turn=turn,
                                                by="system",source="result"))
        self.collect(3,"dialogue_board",("work","handoff","memory"),"""
            SELECT b.at stamp,b.rowid seq,b.room,b.n,json_extract(b.data,'$.type'),json_extract(b.data,'$.person'),
              coalesce(json_extract(b.data,'$.previous'),(SELECT json_extract(a.data,'$.person') FROM dialogue_board a
                WHERE a.room=b.room AND a.subject=b.subject AND a.n<b.n ORDER BY a.n DESC LIMIT 1)),
              json_extract(b.data,'$.text')='',json_extract(b.data,'$.done'),json_extract(b.data,'$.source.turn')
            FROM dialogue_board b""",_board)

        def handoff(room,key,actor):
            from .room_handoffs import _round
            row = self.db.execute("SELECT id,turn,at,mode,text,quote FROM dialogue_turns WHERE room=? AND id=?",
                                  (room,key)).fetchone()
            info = _round(self.db,room,row)
            dest = next((p for p in info["members"] if p["actor"]==actor), None)
            check(dest and dest["received"])
            sources = dest["links"]
            return _entry("handoff","核对成员转交并收到回复",f"共核对 {len(sources)} 条来源意见。",
                          by="system",source="result",actor=actor,others=[p["actor"] for p in sources],
                          room=room,turn=info["turn"])

        self.collect(4,"dialogue_work dialogue_turns",("handoff",),"""
            SELECT w.finished stamp,w.job seq,t.room,t.id,w.actor FROM dialogue_work w
            JOIN dialogue_turns t ON w.turn=t.id WHERE w.status='answered'
            AND json_type(w.result,'$.handoff')='object'""",handoff)

        def file_event(room,key,actor,verified):
            from .room_transfers import _receipt
            receipt = _receipt(self.db,room,key)
            via = receipt["source"]
            title = "核对同区文件下载" if verified else "转交同区文件" if via else "送入同区收件箱"
            return _entry("handoff",title,"仅本机文件记录，不代表成员已阅。",room=room,turn=receipt["turn"],
                          actor=actor,others=[via["actor"]] if via and not verified else [],
                          source="result" if verified else "journal")

        for rank, stamp in ((5,"t.at"),(6,"i.verified")):
            self.collect(rank,"room_files room_inbox dialogue_turns",("handoff",),f"""
                SELECT {stamp} stamp,i.rowid seq,f.room,f.id,i.actor,{rank==6} FROM room_inbox i
                JOIN room_files f ON f.id=i.file JOIN dialogue_turns t ON t.id=f.id AND t.room=f.room""",file_event)

    def history(self, book, scope):
        from . import dialogue_incidents
        self.collect(7,"member_audit_log",("authorization","routine"),"""
            SELECT at stamp,n seq,actor,kind,action,value,threads,used,reserved FROM member_audit_log""",_setting)
        self.collect(8,"room_context_log dialogue_work",("context",),"""
            SELECT json_extract(l.event,'$.at') stamp,l.rowid seq,l.room,l.n,json_extract(l.event,'$.op'),
              json_extract(l.event,'$.threshold'),json_extract(l.event,'$.auto'),json_extract(l.event,'$.reading.turn'),w.actor
            FROM room_context_log l LEFT JOIN dialogue_work w ON w.job=json_extract(l.event,'$.reading.job')""",
            _compression)
        if self.kind in (None,"memory") and "member_preferences" in self.tables:
            self.collect(9,"member_preferences",("memory",),"""
                SELECT p.at stamp,p.rowid seq,p.actor,p.revision,p.author,p.field,p.text='',p.source,
                  (SELECT max(q.revision) FROM member_preferences q WHERE q.actor=p.actor AND q.field=p.field
                   AND q.revision<p.revision) FROM member_preferences p""",_preferences(self.db))
        if scope and not self.actor:
            self.collect(10,"channel_desk_choices",("channel",),"""
                SELECT at stamp,rowid seq,kind,choice FROM channel_desk_choices WHERE scope=:scope""",
                lambda kind,choice:_entry("channel","旧频道"+_CHANNEL[kind]+"，选择"+_CHOICE[choice],
                                          "仅在本机记录决定，未向旧频道发出指令。"),scope=scope)
        if not self.actor:
            verified = set()
            def choice(topic,version,op):
                if topic not in verified:
                    book._read(self.db,topic)
                    verified.add(topic)
                return _entry("memory",_MEMORY[op],f"讨论记录第 {_number(version)} 条。",topic=topic)

            self.collect(11,"notes topics",("memory",),"""
                SELECT json_extract(body,'$.at') stamp,rowid seq,topic,version,json_extract(body,'$.change.kind')
                FROM notes WHERE json_extract(body,'$.change.kind') IN
                ('choose','clear','outcome','remember','forget','withdraw','revise')""",choice)
        self.collect(12,"member_routine_runs",("routine",),"""
            SELECT json_extract(result,'$.at') stamp,n seq,actor,kind,json_extract(result,'$.total'),
               json_extract(result,'$.due') FROM member_routine_runs WHERE :person IS NULL OR actor=:person""",
            lambda actor,kind,total,due:_entry("routine","生成"+_ROUTINE[kind],f"当时共 {_number(total)} 项。",
                                                actor=actor,source="snapshot",by="system" if due else "owner"))
        # Only settled jobs still visible to the incident history. The owner's
        # timestamp and sequence are independent of the original work result.
        self.collect(13,"dialogue_incident_log dialogue_work dialogue_turns dialogue_rooms",("incident",),f"""
            SELECT a.at stamp,a.n seq,t.room,t.turn,r.revision,r.people,t.mode,w.actor,w.profile,w.status,a.decision
            {dialogue_incidents._SOURCE} JOIN dialogue_incident_log a ON a.job=w.job
            WHERE {dialogue_incidents._INTERRUPTED} AND (:person IS NULL OR w.actor=:person)""",_incident)


def _legacy_scope(service, book):
    from .channel_desk import _scope
    root = getattr(service.host.workbench,"legacy_source",None)
    if root is None:
        return None
    try:
        return _scope(root,book)
    except (ValueError,OSError):
        return None


def handle(service, body):
    if getattr(service.host,"personal_space",False) is not True:
        raise Refusal("PERSONAL_SPACE_REQUIRED")
    check(isinstance(body,dict) and set(body)<={"kind","actor","start","end","before"})
    book = service.check()
    with book._db() as db:
        page = _Page(db,body)
        scope = _legacy_scope(service,book) if page.kind in (None,"channel") and not page.actor else None
        page.work()
        page.history(book,scope)
        if scope:
            check(_legacy_scope(service,book)==scope,"旧频道来源已变化，请刷新后再查看。")
        service.check()
    service.check()
    items = sorted(page.entries,key=lambda e:e["cursor"],reverse=True)
    return dict(version=1,actionAllowed=False,rows=items[:_LIMIT],partial=page.partial,
                legacy=bool(scope),next=items[_LIMIT-1]["cursor"] if len(items)>_LIMIT else None)

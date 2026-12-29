"""Owner-selected text from a private desk to one commissioned development project.

No background discovery, import or outbound queue. The source stays in the
personal decision partition. Only the selected text and an opaque request key
enter the existing mandate transaction. A project never becomes a desk operator.
"""
from contextlib import closing, contextmanager
import fcntl
import os
import secrets
import stat

from batch2_protocol import Refusal, digest
from verification.review_sources import HEX, directory, require
from . import development_intake as intake, work_order
from .deliberations import ORDER_WAIT_SECONDS
from .engineering import settings
from .personal_space import PersonalSpace, open_space
from .request_identity import request_digest
from .work_site import apart


@contextmanager
def linked_space(profile,project,*materials):
    """A short-lived, explicit owner grant. The other server must be closed."""
    profile=directory(profile,private=True)
    require(project is not None,"请指定已经授权或正在开设的源码维护工程。")
    for path in (project,*materials):
        if path is not None:
            apart(profile,path)
    lock=profile/".running"
    fd=os.open(lock,os.O_NOFOLLOW|os.O_RDONLY|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid==os.getuid() and info.st_nlink==1)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("个人空间正在使用，请先正常停止该服务再连接。") from None
        require(os.path.samestat(info,lock.lstat()))
        yield open_space(profile)
    finally:
        os.close(fd)


def attach(host,personal):
    """Called only by the owner launcher after validating both application directories."""
    require(not hasattr(host.workbench,"personal_intake")
            and getattr(host,"rehearsal",None) is False
            and getattr(getattr(host,"changes",None),"commissioned",False) is True
            and isinstance(personal,PersonalSpace),"只允许连接本人的个人空间与受托工程。")
    owner=_Connection(host,personal)
    owner.authority()
    host.workbench.personal_intake=owner


def _eligible(note):
    return (note["status"]=="open" and not note["hidePreview"]
            and note["history"][0]["kind"]=="create" and "costSnapshot" not in note)


def _revised(note):
    return any(event["kind"]=="revise" for event in note["history"])


def request_key(binding,topic,destination):
    """One durable key for both explicit transfer and its owner-only return path."""
    return intake.PERSONAL_REQUEST+digest([binding,topic,destination])


class _Connection:
    def __init__(self,host,personal):
        self.host=host
        self.manager=host.changes
        self.book=personal.deliberations
        self.data=host.workbench.root.parent.parent
        apart(self.data,personal.root.parent.parent)
        self.connection=secrets.token_hex(16)
        self.destination=digest([host.scope,self.manager.ref,self.manager.config])
        self.project=f"{self.data.name} · {host.scope['project_id']}"

    def _seats(self):
        if self.book.authorize() is not True:
            raise Refusal("DISCUSSION_GRANT_REVOKED")
        return self.manager.assigned_team()

    def authority(self):
        seats=self._seats()
        manager=self.manager
        conf=settings(self.data,None,None,None,None)
        policy=work_order.configuration(conf["engineer"],conf["reviewer"],conf["orders"])
        if (self.host.rehearsal is not False or manager.host is not self.host
                or conf["reviewer"]!=self.host.trusted_reviewer or policy!=manager.config
                or self.destination!=digest([self.host.scope,manager.ref,manager.config])
                or conf["sources"]!=digest({i["path"]:i["sha256"] for i in manager.base["inventory"]})):
            raise Refusal("CHANGED_ENGINEERING_GRANT")
        return seats

    def _ref(self,topic):
        # Session-local selection. It cannot be used as an engineering request identifier.
        return digest([self.connection,topic])

    def _key(self,topic):
        # Stable across revisions, reconnects and restarts. No topic id in the new project.
        return request_key(self.book.binding,topic,self.destination)

    def _existing(self,db,topic):
        key=self._key(topic)
        row=intake.lookup(db,key)
        if not row:
            return None
        checksum,gid=row
        order=self.manager.mandate(gid)
        text=intake.effective_text(self.manager,order)
        require(request_digest(self.manager.body(text,key))==checksum)
        self.host._check_goal(gid)
        return gid,text

    def _items(self,source,db):
        rows=[]
        for (topic,) in source.execute("SELECT id FROM topics ORDER BY updated DESC,id"):
            note,_=self.book._read(source,topic)
            if _eligible(note):
                title=note["text"].strip()
                item=dict(ref=self._ref(topic),title=title[:72]+("…" if len(title)>72 else ""),
                          revised=_revised(note))
                existing=self._existing(db,topic)
                if existing:
                    item["goalId"]=existing[0]
                rows.append(item)
        return dict(items=rows)

    def _select(self,source,ref):
        if not HEX.fullmatch(ref):
            raise KeyError(ref)
        topic=next((t for (t,) in source.execute("SELECT id FROM topics") if self._ref(t)==ref),None)
        if topic is None:
            raise KeyError(ref)
        note,head=self.book._read(source,topic)
        if not _eligible(note):
            raise Refusal("PRIVATE_NOTE_UNAVAILABLE")
        return topic,note,head

    def _preview(self,db,ref,topic,note,head,seats):
        config=self.manager.config
        paths=sorted(row["path"] for row in self.manager.base["inventory"])
        identity=digest(["personal-intake/v1",self.connection,self.destination,ref,head,seats])
        result=dict(ref=ref,preview=identity,text=note["text"],revised=_revised(note),
                    project=self.project,engineer=config["engineer"]["member"],
                    reviewer=self.host.trusted_reviewer["member"],sources=len(paths),paths=paths,
                    files=min(config["files"],len(paths)),limit=config["orders"],
                    remaining=intake.remaining(self.manager,db))
        old=self._existing(db,topic)
        if old:
            result.update(goalId=old[0],changedSinceOrder=old[1]!=note["text"])
        elif getattr(self.manager,"local_text",False):
            from . import text_scope
            try:
                result["textPlan"]=text_scope.admit(self.manager,note["text"]).preview()
            except text_scope.NotApplicable as exc:
                result["textIssue"]=str(exc)
        return result

    def handle(self,ref,body):
        require(body is None or (ref and type(body) is dict and body.keys()=={"preview"}
                                and type(body["preview"]) is str and HEX.fullmatch(body["preview"])),
                "请先核对所选想法和工程授权。")
        return self._resolve(ref,body)

    def handoff(self,topic,approval,*,engineering=False,after_commit=None):
        """Only the desktop can carry an in-memory approval across a handoff."""
        require(type(engineering) is bool and callable(approval) and self.manager.commissioned
                and self.manager.local_text is (not engineering))
        require(after_commit is None or engineering and callable(after_commit))
        return self._resolve(self._ref(topic),None,approval,after_commit)

    def _resolve(self,ref,body,approval=None,after_commit=None):
        writing=body is not None or approval is not None
        # A submit uses BEGIN IMMEDIATE in the *source* partition to serialize
        # withdrawal/hide/revision against selection. It writes no event there.
        with self.book._db(write=writing,timeout=ORDER_WAIT_SECONDS if writing else 5.0) as source:
            # Decisions and assignments may change while waiting for the first sender.
            seats=self.authority()
            with closing(intake._db(self.manager,read_only=True)) as db:
                db.execute("BEGIN")
                if not ref:
                    result=self._items(source,db)
                else:
                    topic,note,head=self._select(source,ref)
                    result=self._preview(db,ref,topic,note,head,seats)
            if not writing:
                require(seats==self.authority())
                return result
            if approval is None:
                require(body["preview"]==result["preview"],"个人想法或工程岗位已变化，请重新核对。")
            else:
                approval(topic,head,seats,result)
            if "goalId" in result:
                require(not result["changedSinceOrder"])
                return dict(id=result["goalId"])
            if "textIssue" in result:
                from .text_scope import NotApplicable
                raise NotApplicable(result["textIssue"])
            if not result["remaining"]:
                raise Refusal("ENGINEERING_ORDER_LIMIT")

            checked = None
            def confirm(order):
                nonlocal checked
                require(intake.effective_text(self.manager,order)==note["text"] and order["team"]==seats
                        and seats==self.authority(),"记录或受托岗位发生变化。")
                # This check runs again under the destination write lock. A
                # desktop or installation may have changed while we waited.
                if approval is not None:
                    approval(topic,head,seats,result)
                # The file-based grants are independent of the note's SQL
                # lock. Check them again after the two potentially slow reads.
                require(seats==self._seats(),"记录或受托岗位发生变化。")
                checked = order

            view=self.host.submit_text(note["text"],request_id=self._key(topic),check_source=confirm,
                                       expected_remaining=result["remaining"] if approval is not None else None)
            self.host._check_goal(view["id"])
            if after_commit is not None:
                # The order remains authoritative even if the separate grant
                # fails. Reuse the exact mandate and the same locked note.
                require(checked is not None and checked["goal"] == view["id"])
                after_commit(checked,lambda: confirm(checked))
            return dict(id=view["id"])

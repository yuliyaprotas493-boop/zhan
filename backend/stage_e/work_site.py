"""Local role terminals share immutable inputs, never the workbench's bearer credential.

The app is the sole authority for a goal. Reading the workbench here does not
open a ProjectHost, allocate a lease, dispatch, mutate the ledger or grant access.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from tempfile import TemporaryDirectory

from batch2_protocol import digest
from members.constitution import FUNCTIONS
from members.studio import _holder
from verification.review_mandate import verified_contents
from verification.review_sources import checksum, directory, parse, read, require
from .change_archive import _path
from .change_set import compile_changes, patches, _inventory
from .decision_costs import _reader, stable_read
from .local_project import _publish
from .project_sources import MAX_TEXT, read_source
from .request_identity import acquire_command, request_digest
from . import work_order as protocol

HEX = re.compile(r"[a-f0-9]{64}")


def apart(left,right):
    left,right=left.resolve(),right.resolve()
    require(not left.is_relative_to(right) and not right.is_relative_to(left),
            "身份、项目、本机数据和交回副本必须保存在互相独立的目录。")


def fresh(path):
    path=Path(path).absolute()
    directory(path.parent)
    require(path.resolve()==path and not os.path.lexists(path),"需要一个新的目录。")
    return path


def record(root,kind,ref):
    require(type(ref) is str and HEX.fullmatch(ref))
    tag, data=parse(read(root/"records"/ref,protocol.LIMIT+1024))
    require(tag==kind and digest([kind,data])==ref)
    return data


def catalogue(sources):
    seen={}
    rows=[]
    for name,h in sorted(sources.items()):
        _path(name,seen)
        item=dict(path=name,sha256=h)
        rows.append(dict(**item,ref=digest(["source",dict(text=json.dumps(item,sort_keys=True))])))
    return rows


def materials(source,inventory=None,*,sealed=False):
    source=directory(source)
    private=sealed and any(p.startswith(".") for p in source.parts)
    if private:
        require(source.name=="samples")
    captured=verified_contents(source,inventory,sealed=private)
    files={}
    seen={}
    for name,raw in sorted(captured.items()):
        _path(name,seen)
        require(b"\x00" not in raw and "\r" not in raw.decode().replace("\r\n",""),
                "只接收总计至多 4 MiB 的 UTF-8 源码，换行应为 LF 或 CRLF。")
        files[name]=raw
    return files


def write_copy(destination,files):
    destination=fresh(destination)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        folder=Path(tmp)/"source"
        folder.mkdir(mode=0o700)
        for name,raw in files.items():
            target=folder/name
            target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with target.open("xb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
        require(not os.path.lexists(destination))
        folder.rename(destination)


@contextmanager
def command(data,goal,*,wait=0,exclusive=False):
    root=directory(data,private=True)/"work"
    require(type(goal) is str and re.fullmatch(r"g-[a-f0-9]{10}",goal),"请指定已登记的工单。")
    lock=directory(root/"goals"/goal)/".command.lock"
    fd=os.open(lock,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        st=os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and st.st_nlink==1)
        acquire_command(fd,fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH,wait=wait)
        require(os.path.samestat(st,lock.lstat()))
        yield
    finally:
        os.close(fd)


def current_terms(db,engineer,reviewer):
    """Read the same effective terms for an owner's preview and an existing order."""
    cursor=db.cursor()
    cursor.row_factory=sqlite3.Row
    current={}
    for role,_,_ in FUNCTIONS:
        term=_holder(cursor,"core."+role,details=True)
        require(term and term["member_id"]!=engineer["member"]
                and (role=="review" or term["member_id"]!=reviewer["member"]),
                "项目的原始任期不再有效。")
        current[role]=(term["member_id"],term["assignment_id"])
    require(len({member for member,_ in current.values()})==len(FUNCTIONS))
    return current


def check_terms(db,seats,engineer,reviewer):
    """Check all roles in one registry view, including same-person reappointments."""
    current=current_terms(db,engineer,reviewer)
    require(set(seats)==set(current))
    for role,person in seats.items():
        require(person["available"] is True and person["seat"]=="core."+role and
                current[role]==(person["holder"],person["term"]),
                "项目的原始任期不再有效。")


def checked_mandate(work,ref,goal,mref):
    m=record(work,"mandate",mref)
    protocol.file_comparisons(m)
    b=m["body"]
    require(m["reviewProtocol"]==protocol.TRIAL and m["authorVersion"]==1 and m["goal"]==goal
            and b==dict(text=b["text"],requestId=b["requestId"],project=ref,executionMode="development"))
    return m


def check_registration(db,root,goal,mref,m,limit):
    b=m["body"]
    require(db.execute("SELECT digest,goal FROM requests WHERE request=?",(b["requestId"],)).fetchall()
            ==[(request_digest(b),goal)])
    require(db.execute("SELECT mandate FROM development_orders WHERE goal=?",(goal,)).fetchall()
            ==[(mref,)] and db.execute("SELECT COUNT(*) FROM development_orders").fetchone()[0]<=limit)
    if "afterReturn" in m:
        from .owner_return import check_revision
        check_revision(db,root,m)


class Site:
    """Check both the submitted claim and the current assignment terms on each read."""
    def __init__(self,data,goal,*,accepted=False):
        require(type(accepted) is bool)
        self.accepted=accepted
        self.data=directory(data,private=True)
        self.work=directory(self.data/"work",private=True)
        self.source=directory(self.data/"samples")
        self.office=directory(self.data/"organization",private=True)
        self.private=directory(self.work/"private",private=True)
        require(re.fullmatch(r"g-[a-f0-9]{10}",goal))
        self.goal=goal
        self.folder=directory(self.work/"goals"/goal)
        self.ref=parse(read(self.work/"order.json",128))
        self.base=record(self.work,"plan",self.ref)
        self.config=self.base["development"]
        self.authority=parse(read(self.work/"authority.json",16384))
        self.engineer,self.reviewer=self.config["engineer"],self.authority["reviewer"]
        protocol.validate_config(self.config)
        require(self.config==protocol.configuration(self.engineer,self.reviewer,self.config["orders"]))
        org=parse(read(self.office/"organization.json",128))
        require(re.fullmatch("org_[a-f0-9]{32}",org) and parse(read(self.office/"roster-v1.json",128))==org)
        self.scope=dict(org_id=org,project_id="p-"+digest([str(self.source),str(self.work)])[:24],
                        project_root_digest=digest(str(self.source)))
        self.registry=self.office/"members"/checksum(org.encode())/"registry.sqlite3"
        require(self.base["objective"]==protocol.OBJECTIVE and all(self.base[k]==v for k,v in self.scope.items()))
        require(self.authority==dict(reviewer=self.reviewer, rehearsal=False, manageSeats=self.scope,
                                    deliberations=self.scope, development=dict(scope=self.scope,policy=self.config)))
        self.mref=parse(read(self.folder/"mandate.json",128))
        self.mandate=checked_mandate(self.work,self.ref,goal,self.mref)
        self.sources={k:i["sha256"] for k,i in _inventory(self.base["inventory"]).items()}
        require(sorted(self.base["inventory"],key=lambda x:x["path"])==catalogue(self.sources))
        self.current()

    @stable_read
    def current(self):
        require(not any(os.path.lexists(self.work/n) for n in ("REVOKED","DEVELOPMENT_REVOKED","GOVERNANCE_REVOKED"))
                and not any(os.path.lexists(self.folder/n) for n in
                            ("development-paused","development-stop.json")),
                "项目已撤权、任务已暂停或结束。")
        acceptance=self.folder/"acceptance.json"
        require(os.path.lexists(acceptance)==self.accepted,"此操作与工单的签收状态不符。")
        if self.accepted:
            signed=parse(read(acceptance))
            require(signed["pending"] is False and signed["binding"]["goal"]==self.goal
                    and signed["binding"]["rehearsal"] is False,"请等待原工单签收完成。")
        require(parse(read(self.work/"authority.json",16384))==self.authority
                and parse(read(self.work/"order.json",128))==self.ref
                and parse(read(self.folder/"mandate.json",128))==self.mref)
        m=self.mandate
        with _reader(self.work/"goals/.requests.sqlite3") as db:
            check_registration(db,self.work/"goals",self.goal,self.mref,m,self.config["orders"])
        with _reader(self.registry) as db:
            check_terms(db,m["team"],self.engineer,self.reviewer)
        if self.accepted or (self.folder/"meta.json").exists():
            meta=parse(read(self.folder/"meta.json",32*1024*1024))
            require(type(meta) is dict and not meta.get("paused") and
                    meta.get("status") in ("awaiting_review","running","completed")
                    and (not self.accepted or meta["status"]=="completed"),
                    "任务已暂停或无法继续。")
        return self

    @stable_read
    def owner_decision(self):
        from .owner_return import _decision
        with _reader(self.work/"goals/.requests.sqlite3") as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='development_returns'").fetchone():
                require(not os.path.lexists(self.folder/"owner-return.json"))
                return None
            row=_decision(db,self.work/"goals",self.goal)
            return row[1] if row else None

    def returned_files(self):
        """Start rework from the exact delivered candidate. The signed baseline stays unchanged."""
        back=self.mandate["afterReturn"]
        goal=back["goal"]
        folder=directory(self.work/"goals"/goal)
        plan=record(self.work,"plan",parse(read(folder/"approved-plan.json",128)))
        require(plan["source"]==self.ref and plan["owner_goal"]==goal)
        outputs={job["output"]:job["expected_sha256"] for job in plan["jobs"]}
        require(digest(outputs)==back["outputs"] and len(outputs)==len(plan["jobs"]))
        changed={}
        for output,expected in outputs.items():
            require(output.startswith("candidate/") and output[10:] in self.sources)
            source=dict(path=f"work/{goal}/{output}",sha256=expected)
            changed[output[10:]]=read_source(folder/"files",source,MAX_TEXT)
        return changed

    def ticket(self,number):
        from .change_proof import check_trial_evidence
        require(type(number) is int and number in (1,2))
        m=self.mandate
        previous=None
        if number==2:
            old,raw=self.trial(1)
            first=checksum(raw)
            folder=self.private/"trial-requests"
            decision=parse(read(folder/(first+".decision"),8192))
            require(decision==parse(read(self.folder/"decision-1.json",8192)) and
                    decision["record"]["decision"]=="revise")
            protocol.verify(self.reviewer,decision["record"],decision["signature"])
            check_trial_evidence(raw,decision["record"],read(folder/(first+".evidence"),32*1024*1024),self.reviewer)
            previous=dict(request=first,decision=digest(decision),reason=decision["record"]["reason"],
                          outputs=digest(old["outputs"]))
        fields=dict(scope=self.scope,goal=self.goal,round=number,baseline=self.ref,original=m["body"]["text"],
                    author=m["team"]["engineering"]["holder"],reviewer=self.reviewer,sources=self.sources)
        ticket=protocol.ticket(fields,self.engineer,digest(m),previous,after_return=m.get("afterReturn"))
        ref=digest(ticket)
        require(parse(read(self.folder/f"order-{number}.json",128))==ref
                and read(self.private/"engineering-requests"/(ref+".json"))==protocol.encoded(ticket))
        return ticket

    def _submission(self,order,entry):
        """Rebuild the exact author statement even before a host has mounted it."""
        notes=entry["result"]
        prop=digest(["proposal",entry])
        jobs=compile_changes(self.source,self.base["inventory"],notes["edits"],limit=self.config["files"])
        plan=dict(**self.scope,policy_version=1,objective=order["original"].strip(),owner_goal=self.goal,
                  lanes=self.base["lanes"],index_ref=self.base["index_ref"],jobs=jobs,
                  source=self.ref,proposal=prop,acceptance=notes["acceptance"])
        packet={k:order[k] for k in ("scope","goal","original","round","author","baseline","reviewer","sources")}
        packet.update(protocol=protocol.TRIAL,plan=digest(plan),understanding=notes["understanding"],
                      rationale=notes["rationale"],acceptance=notes["acceptance"],
                      patch=patches(self.source,self.base["inventory"],jobs)["forward"],
                      outputs={j["output"]:j["expected_sha256"] for j in jobs})
        packet["submission"]=protocol.check_entry(order,entry,packet)
        return packet

    def trial(self,number):
        """Reconstruct an unsigned or signed functional trial without using a host object."""
        order=self.ticket(number)
        entry=self.entry(order)
        prop=digest(["proposal",entry])
        require(parse(read(self.folder/f"proposal-{number}.json",128))==prop and record(self.work,"proposal",prop)==entry)
        packet=self._submission(order,entry)
        raw=protocol.encoded(packet)
        ref=checksum(raw)
        require(parse(read(self.folder/f"trial-{number}.json",128))==ref and
                read(self.private/"trial-requests"/(ref+".json"),protocol.LIMIT)==raw)
        return packet,raw

    def pending_progress(self):
        """Report who owes the next handoff. Never infer liveness or grant approval."""
        number=self.latest()
        if number==1 and not os.path.lexists(self.folder/"order-1.json"):
            return None  # Registration may be durable before publication of the ticket.
        if os.path.lexists(self.folder/f"trial-{number}.json"):
            _,raw=self.trial(number)
            step=self._review_step(number,raw)
        else:
            order=self.ticket(number)
            require(not any(os.path.lexists(self.folder/name) for name in
                            ("meta.json","approved-plan.json",f"decision-{number}.json")))
            candidate=self.private/"engineering-requests"/(digest(order)+".candidate")
            proposal=self.folder/f"proposal-{number}.json"
            if os.path.lexists(candidate):
                entry=self.entry(order)
                self._submission(order,entry)
                if os.path.lexists(proposal):
                    ref=digest(["proposal",entry])
                    require(parse(read(proposal,128))==ref and record(self.work,"proposal",ref)==entry)
                step="candidate"
            else:
                require(not os.path.lexists(proposal))
                step="author"
        return dict(round=number,step=step)

    def _review_step(self,number,raw):
        from .change_proof import EVIDENCE_LIMIT, check_trial_evidence
        folder=directory(self.private/"trial-requests",private=True)
        ref=checksum(raw)
        decision=folder/(ref+".decision")
        local=self.folder/f"decision-{number}.json"
        advanced=any(os.path.lexists(self.folder/name) for name in ("approved-plan.json","meta.json"))
        if os.path.lexists(decision):
            reply=parse(read(decision,8192))
            require(set(reply)=={"record","signature"})
            protocol.verify(self.reviewer,reply["record"],reply["signature"])
            signed=reply["record"]
            require(set(signed)=={"request","decision","reason","evidence"} and signed["request"]==ref
                    and signed["decision"] in ("revise","pass") and HEX.fullmatch(signed["evidence"]))
            try:
                proof=read(folder/(ref+".evidence"),EVIDENCE_LIMIT)
                check_trial_evidence(raw,signed,proof,self.reviewer)
                if self.reviewer["family"].casefold()==protocol.LOCAL_REVIEW:
                    from verification.review_context import bind
                    bind(folder,raw,self.reviewer,proof)
            except (FileNotFoundError,ValueError,KeyError,TypeError,AttributeError):
                # An incomplete handoff is not an approval. If the project
                # already recorded this answer any mismatch is a hard failure.
                require(not advanced and not os.path.lexists(local))
                return "reviewIssue"
            if os.path.lexists(local):
                require(parse(read(local,8192))==reply)
                if advanced:
                    require(signed["decision"]=="pass")
                    approved=parse(read(self.folder/"approved-plan.json",128))
                    plan=record(self.work,"plan",approved)
                    require(plan["owner_goal"]==self.goal and plan["source"]==self.ref
                            and plan["trial"]==ref and plan["decision"]==digest(reply))
                    if os.path.lexists(self.folder/"meta.json"):
                        from .project_jobs import proposal
                        meta=parse(read(self.folder/"meta.json",32*1024*1024))
                        require(meta["goalId"]==self.goal and meta["generation"]==1
                                and meta["text"]==self.mandate["body"]["text"].strip()
                                and meta["kernelPlan"]["objective"]==meta["text"]
                                and meta["proposal"]==proposal(approved,plan,self.goal))
                        if meta["status"]=="awaiting_review":
                            return "receipt"
                    return "processing"
            require(not advanced)
            return "reviewReply"
        require(not advanced and not os.path.lexists(local))
        if self.reviewer["family"].casefold()==protocol.LOCAL_REVIEW:
            from verification.review_context import pending_review,UNRESOLVED
            held,assigned,_=pending_review(folder,raw,self.reviewer)
            if assigned:
                return "reviewClaimed"
            if held:
                # A verified addendum is the opinion itself. Only a signed
                # interruption notice identifies an unresolved invocation.
                return "reviewUnresolved" if held.get("protocol")==UNRESOLVED else "reviewHeld"
        if protocol.received(folder,self.mandate,number,ref,self.reviewer):
            return "reviewReceived"
        return "review"

    def entry(self,order):
        raw=read(self.private/"engineering-requests"/(digest(order)+".candidate"),protocol.LIMIT)
        entry=parse(raw)
        require(raw==protocol.encoded(entry))
        return entry

    def latest(self):
        return 2 if os.path.lexists(self.folder/"order-2.json") else 1

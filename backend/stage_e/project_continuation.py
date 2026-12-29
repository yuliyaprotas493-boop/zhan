"""An owner's continuing permission for a closed set of already registered orders.

Only the installed desktop can offer a handoff. Never copy the work or the
signatures into this index. The work order journal and project stay authoritative.
"""
from contextlib import closing, contextmanager
from dataclasses import astuple, dataclass
import os
from pathlib import Path
import re
import secrets
import sqlite3
from time import time_ns

from batch2_protocol import digest
from verification.review_sources import HEX, checksum, directory, parse, read, require
from . import personal_space, text_programs, text_scope, work_site
from .decision_costs import _reader, stable_read
from .local_project import _new_file
from .project_shelf import Shelf, _regular, _title, readable_work

_PROTOCOL="zhan.continued-project.v1"
_GOAL=re.compile(r"g-[0-9a-f]{10}")
_ACTIVE="granted"
_FINAL=("returned","stopped","attention")
_FIELDS="id, revision, title, binding, orders, returned, phase, member, package"
_ROWS=f"""SELECT {_FIELDS} FROM grants
 WHERE sequence IN (SELECT max(sequence) FROM grants GROUP BY id)
 ORDER BY sequence"""


def check_profile(profile,owner):
    record=personal_space._sealed(profile)
    desk=profile/"desk"
    require(digest(record)==owner and not any(os.path.lexists(desk/name)
                for name in ("REVOKED","DELIBERATIONS_REVOKED")))
    expected=dict(org_id=record["organization"],project_id="p-"+digest([personal_space._SCHEMA,record])[:24])
    require(parse(read(desk/"authority.json",4096))==dict(deliberations=expected))
    return True


def mandates(data):
    """No selection by client. Every order, including a revision, is part of the binding."""
    root=directory(data/"work/goals")
    with _reader(root/".requests.sqlite3") as db:
        rows=db.execute("SELECT goal,mandate FROM development_orders ORDER BY goal LIMIT 65").fetchall()
    require(len(rows)<=64 and len(dict(rows))==len(rows))
    require(all(type(gid) is type(ref) is str and _GOAL.fullmatch(gid) and HEX.fullmatch(ref)
                for gid,ref in rows))
    return dict(rows)


def batch_binding(owner,package,plan,ref,orders):
    stable={k:v for k,v in plan.items() if k!="preview"}
    return digest([_PROTOCOL,owner,package,stable,ref,orders])


def observe_order(folder):
    """Only a hint to the desktop. Reopening the project verifies all evidence."""
    if not os.path.lexists(folder):
        return "pending",None  # only the project can publish a committed order
    directory(folder)
    path=folder/"verification-report.json"
    if os.path.lexists(path):
        report=parse(read(path,4*1024*1024))
        require(type(report) is dict)
        if (report.get("verdict")=="PASS" and report.get("integrity_passed") is True
                and report.get("task_passed") is True
                and (report.get("automaticDeliveryCheck") is True or report.get("ownerRequested") is True)):
            meta=parse(read(folder/"meta.json",32*1024*1024))
            key=report.get("verifiedCapsule")
            require(type(key) is str and HEX.fullmatch(key) and type(meta) is dict
                    and meta.get("status")=="completed" and meta["capsule"]["integrity"]==key)
            return "returned",meta
        if report.get("verdict")!="PENDING":
            return "attention",None
    if any(os.path.lexists(folder/name) for name in
           ("development-paused","development-stop.json","acceptance.json","owner-return.json")):
        return "attention",None
    if os.path.lexists(folder/"meta.json"):
        meta=parse(read(folder/"meta.json",32*1024*1024))
        if meta["paused"] or meta["status"] not in ("running","awaiting_review","completed"):
            return "attention",None
    return "pending",None


@dataclass(frozen=True)
class Batch:
    data: Path
    plan: dict
    orders: dict
    binding: str
    relay: bool = False

    @property
    def root(self):
        return self.data/"work/goals"

    def progress(self,*,pending=None):
        """Index file returns only. Personal UI never pronounces a verdict."""
        returned=blocked=0
        for gid in self.orders:
            phase,_=observe_order(self.root/gid)
            if phase=="returned":
                returned+=1
            elif phase=="attention":
                blocked+=1
            elif pending is not None:
                pending.append(gid)
        return returned,len(self.orders)-returned-blocked


@stable_read
def checked_orders(data,plan):
    """Apply the same eligibility test before charging and before resuming."""
    orders=mandates(data)
    require(len(orders)+plan["remaining"]==plan["orders"])
    groups={}
    for gid,ref in orders.items():
        phase,_=observe_order(data/"work/goals"/gid)
        if phase!="pending":
            continue
        mandate=work_site.record(data/"work","mandate",ref)
        require(mandate["goal"]==gid)
        seats=mandate["team"]
        groups[digest(seats)]=seats
    if groups:
        org=data/"organization"
        key=parse(read(org/"organization.json",128))
        with _reader(org/"members"/checksum(key.encode())/"registry.sqlite3") as db:
            for seats in groups.values():
                work_site.check_terms(db,seats,plan["engineer"],plan["reviewer"])
    return orders


@stable_read
def capture(profile,owner,seal,slot):
    """Freshly read all authority and source material, apart from the browser's session."""
    text_programs._seal(seal)
    shelf=Shelf(profile,secrets.token_hex(16),lambda:check_profile(profile,owner))
    plan=shelf.inspect(slot)
    require(plan["id"]==slot)
    relay=not text_scope.local(plan["engineer"],plan["reviewer"])
    data=shelf.root/slot/"project"
    work=directory(data/"work",private=True)
    ref=parse(read(work/"order.json",128))
    orders=checked_orders(data,plan)
    binding=batch_binding(owner,seal.digest,plan,ref,orders)
    return Batch(data,plan,orders,binding,relay)


def preview(batch,session):
    _,unfinished=batch.progress()
    if not unfinished:
        return None
    # An ordinary project can only collect existing handoffs. A text offer
    # additionally involves the two installed programs. Never substitute one.
    scope=[_PROTOCOL,session,batch.binding]
    if batch.relay:
        scope.append("relay")
    return dict(orders=len(batch.orders),unfinished=unfinished,preview=digest(scope),
                **({"relay":True} if batch.relay else {}))


def inbox_stamp(data):
    """Wake hint only. All three official publishers install their files atomically."""
    private=readable_work(data)/"private"
    stamps=[]
    for path in (private/"engineering-requests",private/"trial-requests",private/"review-requests"):
        try:
            info=path.lstat()
        except FileNotFoundError:
            stamps.append(None)
        else:
            stamps.append([info.st_dev,info.st_ino,info.st_ctime_ns,info.st_mtime_ns])
    return digest(stamps)


@dataclass(frozen=True)
class Grant:
    id: str
    revision: str
    title: str
    binding: str
    orders: int
    returned: int
    phase: str
    member: str
    package: str

    def check(self,owner):
        require(all(type(k) is str and HEX.fullmatch(k)
                    for k in (self.id,self.revision,self.binding,self.package,self.member)))
        _title(self.title)
        require(self.member==owner and self.phase in (_ACTIVE,*_FINAL)
                and type(self.orders) is type(self.returned) is int
                and 0<=self.returned<=self.orders<=64 and self.orders
                and (self.phase!="returned" or self.orders==self.returned))
        return self

    def view(self,running):
        phase=self.phase
        if phase==_ACTIVE:
            phase="working" if self.revision==running else "queued"
        return dict(id=self.id,title=self.title,orders=self.orders,revision=self.revision,
                    phase=phase,returned=self.returned)


def grant_stamp(row, *, withdrawn=False):
    """A stop or a replacement invalidates even a still-open preview.

    Return counts may advance without changing what the owner authorized.
    """
    if row is None:
        return digest(None)
    phase = "stopped" if withdrawn and row.phase in (_ACTIVE,"attention") else row.phase
    return digest([row.id,row.revision,row.binding,row.member,row.package,phase])


class Journal:
    """One live grant per project. No database creation during listing or a normal return."""
    def __init__(self,profile,owner):
        self.profile,self.owner=profile,owner
        self.file=profile/"continued-projects.sqlite3"

    def exists(self):
        return os.path.lexists(self.file)

    def _initialize(self):
        # A failed first issue must never strand a zero-byte journal at the
        # shared path. Publish the whole empty schema once, before the grant.
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("""CREATE TABLE grants (
                sequence INTEGER PRIMARY KEY, id TEXT NOT NULL, revision TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL, binding TEXT NOT NULL, orders INTEGER NOT NULL,
                returned INTEGER NOT NULL, phase TEXT NOT NULL, member TEXT NOT NULL,
                package TEXT NOT NULL, issued INTEGER NOT NULL, changed INTEGER NOT NULL) STRICT""")
            db.execute("CREATE UNIQUE INDEX one_open ON grants(id) WHERE phase='granted'")
            _new_file(self.file,db.serialize())
        fd=os.open(self.profile,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    @contextmanager
    def _open(self,*,create=False,write=False):
        directory(self.profile,private=True)
        present = self.exists()
        for ext in ("-wal","-shm","-journal"):
            path=self.file.with_name(self.file.name+ext)
            try:
                _regular(path)
            except FileNotFoundError:
                pass
            else:
                require(present)
        if not present:
            require(create and write)
            self._initialize()
        _regular(self.file)
        mode="rw" if write else "ro"
        with closing(sqlite3.connect(self.file.as_uri()+"?mode="+mode,uri=True,timeout=4)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            if write:
                db.execute("PRAGMA synchronous=FULL")
                db.execute("BEGIN IMMEDIATE")
            else:
                db.execute("BEGIN")
            yield db
            if write:
                db.commit()

    def entries(self):
        if not self.exists():
            return []
        with self._open() as db:
            return [Grant(*row).check(self.owner) for row in db.execute(_ROWS)]

    def _current(self,db,slot):
        row=db.execute(f"SELECT {_FIELDS} FROM grants WHERE id=? ORDER BY sequence DESC LIMIT 1",
                       (slot,)).fetchone()
        return Grant(*row).check(self.owner) if row else None

    def current(self,slot):
        if not self.exists():
            return None
        with self._open() as db:
            return self._current(db,slot)

    def live(self,grant):
        row=self.current(grant.id)
        return bool(row and row.revision==grant.revision and row.phase==_ACTIVE
                    and row.binding==grant.binding and row.package==grant.package)

    def issue(self,batch,package,*,confirm=None,replacing=None):
        check_profile(self.profile,self.owner)
        returned,unfinished=batch.progress()
        require(unfinished>0)
        row=Grant(batch.plan["id"],secrets.token_hex(32),batch.plan["title"],batch.binding,
                  len(batch.orders),returned,_ACTIVE,self.owner,package).check(self.owner)
        now=time_ns()
        with self._open(create=True,write=True) as db:
            if replacing is not None:
                require(grant_stamp(self._current(db,row.id)) == replacing)
            db.execute(f"INSERT INTO grants ({_FIELDS},issued,changed) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (*astuple(row),now,now))
            if confirm is not None:
                confirm()
            check_profile(self.profile,self.owner)
        return row

    def update(self,row,phase,returned=None):
        require(phase in (_ACTIVE,*_FINAL))
        if returned is None:
            returned=row.returned
        require(type(returned) is int and 0<=returned<=row.orders and
                (phase!="returned" or returned==row.orders))
        with self._open(write=True) as db:
            args=(phase,returned,time_ns(),row.id,row.revision,self.owner,row.binding)
            result=db.execute("""UPDATE grants SET phase=?, returned=max(returned,?), changed=?
                WHERE id=? AND revision=? AND member=? AND binding=? AND phase='granted'""",args)
            return result.rowcount==1

    def observe(self,row,batch):
        """Last read under the project's execution lock, after all writers drain.

        Cancellation may already have committed. In that case the permission
        remains stopped while the final number of returned orders is reconciled.
        """
        require(batch.binding==row.binding and batch.plan["id"]==row.id
                and len(batch.orders)==row.orders and row.member==self.owner)
        count,_=batch.progress()
        require(0<=count<=row.orders)
        if count<=row.returned:
            return False
        with self._open(write=True) as db:
            result=db.execute("""UPDATE grants SET returned=?, changed=?
                WHERE id=? AND revision=? AND member=? AND binding=? AND package=?
                AND phase IN ('granted','stopped') AND returned<?
                AND sequence=(SELECT max(sequence) FROM grants WHERE id=?)""",
                (count,time_ns(),row.id,row.revision,self.owner,row.binding,row.package,count,row.id))
            return result.rowcount==1

    def stop(self,slot,revision,*,expected=None):
        with self._open(write=True) as db:
            row=self._current(db,slot)
            require(row and row.revision==revision and (expected is None or grant_stamp(row)==expected))
            if row.phase in ("stopped","returned"):
                return
            result=db.execute("""UPDATE grants SET phase='stopped', changed=?
                WHERE id=? AND revision=? AND member=? AND phase IN ('granted','attention')
                AND sequence=(SELECT max(sequence) FROM grants WHERE id=?)""",
                (time_ns(),slot,revision,self.owner,slot))
            require(result.rowcount==1)

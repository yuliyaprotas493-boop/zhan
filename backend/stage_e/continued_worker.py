"""Run an already-opened, explicitly delegated local batch with no listening port.

A child isolates project-local runtime globals, never serves the owner's API,
never opens the personal notebook and holds a single project execution lock.
"""
from contextlib import contextmanager, nullcontext
import fcntl
import os
from pathlib import Path
import select
import socket
import struct
import sys
from time import monotonic

from verification.review_sources import HEX, directory, parse, read, require
from . import auto_flow, text_programs, text_service, work_order
from .development import Development
from .local_project import open_project
from .office import bind_office
from .project_continuation import Journal, capture, check_profile, inbox_stamp, mandates
from .project_shelf import Shelf, _regular


@contextmanager
def _claim(data):
    path=data/".running"
    _regular(path)
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"wb") as stream:
        fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        check=path.lstat()
        require(os.path.samestat(check,os.fstat(stream.fileno())) and check.st_nlink==1)
        yield


class Window:
    """A live parent permits stages to start. The project still authorizes every operation."""
    def __init__(self,journal,grant,batch,parent):
        self.desktop,self.row,self.batch=journal,grant,batch
        self.parent=parent
        self.orders=batch.orders
        self.retiring=False
        self.hold=False
        self.inbox=None

    def ready(self,gid=None):
        if self.retiring or self.hold:
            return False
        if gid is not None and gid not in self.orders:
            self.hold=True
            return False
        try:
            if not self.parent() or not self.desktop.live(self.row):
                self.retiring=True
                return False
            check_profile(self.desktop.profile,self.desktop.owner)
            if os.path.lexists(self.batch.data/"work/DELIBERATIONS_REVOKED"):
                self.hold=True
        except Exception:
            self.hold=True
        return not self.hold

    def authorize(self):
        return self.ready() and self.host.changes.check() is True

    def open(self,seal):
        plan=self.batch.plan
        data=self.batch.data
        policy=work_order.configuration(plan["engineer"],plan["reviewer"],plan["orders"])
        os.environ["GENAI_SPANS_DB"]=str(data/"spans.sqlite3")
        work=data/"work"
        require(self.ready() and (work/"order.json").is_file())
        self.host=open_project(work,data/"samples",work_order.OBJECTIVE,
                               organization=data/"organization",development=policy)
        host=self.host
        try:
            authority=parse(read(work/"authority.json",16384))
            require(self.ready() and authority==dict(
                reviewer=plan["reviewer"],rehearsal=False,manageSeats=host.scope,
                deliberations=host.scope,development=dict(scope=host.scope,policy=policy)))
            bind_office(host,authority)
            host.mandated_objective=None
            host.review_questions=False
            host.trusted_reviewer=plan["reviewer"]
            host.rehearsal=host.confirm_plan=host.trial_no_signer=False
            host.approved_objective=None
            host.workbench.trial=seal
            Development(host,authority,None,create=False,continuation=self)
            require(self.authorize() and mandates(data)==self.orders)
            # No personal discussion adapter, server, owner route or alternate dispatcher.
            def publish(_):
                pass
            # An ordinary commission has two independent operators. They alone
            # can sign their work. No key store or local text program is opened.
            programs=(nullcontext() if self.batch.relay else
                      text_service.running(self,self.batch,publish=publish))
            with programs as roles:
                if not self.ready():
                    return "retired" if self.retiring else "attention"
                with auto_flow.running(host,publish):
                    return self.follow(roles)
        finally:
            self.retiring=True
            host.close()

    def follow(self,roles):
        returned=self.row.returned
        next_check=0
        last_change=monotonic()
        previous=None
        while self.ready():
            now=monotonic()
            if now>=next_check:
                require(self.authorize() and mandates(self.batch.data)==self.orders)
                pending=[]
                count,runnable=self.batch.progress(pending=pending)
                require(count>=returned)
                if count==len(self.orders):
                    return "returned"
                if count!=returned:
                    require(self.desktop.update(self.row,"granted",count))
                    returned=count
                if not runnable:
                    return "attention"
                if self.batch.relay and self._yieldable(pending):
                    return "waiting"
                # The queue can be idle during a paused, failed or unacknowledged wave.
                # Do not spin up replacement work or silently retry a held dispatch.
                marker=tuple((gid,self._mtime(gid)) for gid in self.orders)
                if previous!=marker:
                    previous,last_change=marker,now
                needs_check=(roles is not None and roles.holds) or self.host.auto_flow.attention
                if now-last_change>900 or (needs_check and now-last_change>30):
                    return "attention"
                next_check=now+2
            if not self.parent(wait=.4):
                self.retiring=True
                break
        return "retired" if self.retiring else "attention"

    def _yieldable(self,pending):
        # Snapshot before testing queues. A simultaneous publication either
        # invalidates a wait or changes this stamp for the next supervisor scan.
        stamp=inbox_stamp(self.batch.data)
        replies,signatures=[],[]
        for gid in pending:
            target=signatures if (self.batch.root/gid/"meta.json").exists() else replies
            target.append(gid)
        if (self.host.changes.queue.awaiting_replies(replies)
                and self.host.auto_flow.awaiting_signatures(signatures)):
            self.inbox=stamp
            return True
        return False

    def _mtime(self,gid):
        folder=self.batch.root/gid
        try:
            return folder.stat().st_mtime_ns
        except FileNotFoundError:
            return None


def run_child(seal):
    """Installed-only parent channel. This is not a CLI for issuing a grant."""
    text_programs._seal(seal)
    raw=sys.stdin.buffer.read(16385)
    require(0<len(raw)<=16384)
    job=parse(raw)
    require(type(job) is dict and set(job)=={"profile","channel","package","owner","slot","revision"}
            and job["package"]==seal.digest and type(job["channel"]) is int and job["channel"]>2
            and all(type(job[k]) is str and HEX.fullmatch(job[k]) for k in ("owner","slot","revision")))
    profile=directory(Path(job["profile"]),private=True)
    require(profile.is_absolute() and profile.resolve()==profile)
    journal=Journal(profile,job["owner"])
    with socket.socket(fileno=job["channel"]) as link:
        pid,uid,_=struct.unpack("3i",link.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        def parent(wait=0):
            return uid==os.getuid() and pid==os.getppid() and pid>1 and not select.select([link],[],[],wait)[0]
        require(parent() and check_profile(profile,journal.owner))
        row=journal.current(job["slot"])
        require(row and row.revision==job["revision"] and row.package==seal.digest and journal.live(row))
        shelf=Shelf(profile,"0"*32,parent)
        data=shelf.location(row.id)
        require(all(not path.is_relative_to(seal.root) and not seal.root.is_relative_to(path)
                    for path in (data,profile)))
        with _claim(data):
            batch=capture(profile,journal.owner,seal,row.id)
            require(row.binding==batch.binding and data==batch.data and len(batch.orders)==row.orders
                    and row.title==batch.plan["title"])
            window=Window(journal,row,batch,parent)
            if not window.ready():
                return {"status":"retired" if window.retiring else "attention"}
            try:
                returned,runnable=batch.progress()
                if not runnable:
                    return {"status":"returned" if returned==row.orders else "attention"}
                status=window.open(seal)
                if status=="waiting":
                    require(batch.relay and window.inbox)
                    return {"status":status,"inbox":window.inbox}
                return {"status":status}
            finally:
                # The host and both roles have drained, but nobody else can
                # reopen this project until the last observation is committed.
                journal.observe(row,batch)

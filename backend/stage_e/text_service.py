"""Drive durable engineering requests using only the current desktop grant.

Scheduling state is disposable. Authority, limits, phase and completion are all
reloaded from the ordinary project. Each process takes one fixed role.
"""
from contextlib import contextmanager
import logging
import os
import re
import threading
from time import monotonic

from batch2_protocol import Refusal
from verification.review_sources import HEX, parse, read, require
from . import text_programs
from .work_site import materials

_FAILURES=(OSError,ValueError,TypeError,KeyError,RuntimeError,Refusal)
_GOAL=re.compile("g-[a-f0-9]{10}")


def _request(folder,tag,inbox,extension):
    pointer=folder/(tag+"-1.json")
    if not pointer.is_file():
        return None
    uid=parse(read(pointer,128))
    require(type(uid) is str and HEX.fullmatch(uid))
    return uid,os.path.lexists(inbox/(uid+extension))


def pending(folder,private):
    """Cheap wake-up hints, never sufficient to perform work or sign."""
    if any(os.path.lexists(folder/name) for name in
           ("acceptance.json","owner-return.json","verification-report.json",
            "development-stop.json","development-paused")):
        return None
    order=_request(folder,"order",private/"engineering-requests",".candidate")
    if not order:
        return None
    if not order[1]:
        return "engineer",order[0],"edit"
    trial=_request(folder,"trial",private/"trial-requests",".decision")
    if not trial:
        return None
    if not trial[1]:
        return "reviewer",trial[0],"inspect"
    meta=folder/"meta.json"
    if meta.is_file():
        return "reviewer",trial[0],meta.stat().st_mtime_ns
    return None


class Service:
    def __init__(self,current,prior,*,publish=None):
        self.workspace=current
        self.manager=current.host.changes
        self.data=prior.data
        self.plan=prior.plan
        self.engine=text_programs.Launcher(current.host.workbench.trial,current.desktop.profile,current.desktop.owner)
        self.stop=threading.Event()
        self.failures={}
        self.done=set()
        self.waiting={}
        self.holds=set()
        self.publish=current.server.stage_e_hub.publish if publish is None else publish
        self.grants={}
        self.grant_lock=threading.Lock()

    def check_links(self,gid,rid):
        """A wake-up from the existing, separately granted reuse queue."""
        require(_GOAL.fullmatch(gid) and HEX.fullmatch(rid))
        batch=getattr(self.manager,"continuation",None)
        if batch is not None and gid not in batch.orders:
            return
        with self.grant_lock:
            self.grants[gid]=(rid,0,0)

    def _links(self):
        from .reuse_grant import _head
        with self.grant_lock:
            requests=self.grants.copy()
        for gid,(rid,tries,retry) in requests.items():
            if self.stop.is_set() or self.workspace.retiring:
                return
            if monotonic()<retry:
                continue
            failed=False
            try:
                head=_head(self.manager,gid)
                if head and head[1]==rid and head[3]==1:
                    require(self.available(self.manager))
                    result=self.engine.invoke("reviewer","links",slot=self.plan["id"],
                                              goal=gid,request_id=rid)
                    failed=result!="done"
            except Exception:
                failed=True
            with self.grant_lock:
                if self.grants.get(gid)!=requests[gid]:
                    continue
                if failed and tries<2:
                    self.grants[gid]=(rid,tries+1,monotonic()+2**(tries+1))
                else:
                    del self.grants[gid]
                    if failed and not self.stop.is_set():
                        logging.warning("File comparison remains unconfirmed for %s",gid)

    def available(self,manager):
        try:
            if (self.stop.is_set() or self.workspace.retiring or self.manager is not manager
                    or self.data/"samples"!=manager.host.project or not self.workspace.authorize()):
                return False
            text_programs._seal(self.engine.seal)
            people=text_programs.binding(self.engine.profile,self.engine.owner,self.plan)
            return (people["engineer"]==manager.config["engineer"] and
                    people["reviewer"]==manager.host.trusted_reviewer)
        except _FAILURES:
            return False

    def originals(self):
        return materials(self.data.parent/"reference"/"samples",
                         {f["path"]:f["sha256"] for f in self.plan["files"]},sealed=True)

    def check(self):
        require(self.available(self.manager))
        self.originals()
        for role in text_programs.ROLES:
            require(self.engine.invoke(role,"check")=="ready")

    def resume_links(self):
        # AutoFlow may have seen an unsigned request during desktop activation,
        # before our worker was attached. The durable grant is authoritative.
        from .reuse_grant import active
        inbox=self.data/"work"/"private"/"reuse-requests"
        for gid,_,rid in active(self.manager):
            if (_GOAL.fullmatch(gid) and HEX.fullmatch(rid) and (inbox/(rid+".json")).is_file()
                    and not any(os.path.lexists(inbox/(rid+ext)) for ext in (".sig",".reject"))):
                self.check_links(gid,rid)

    def _note(self,gid,blocked):
        if (gid in self.holds)!=blocked:
            (self.holds.add if blocked else self.holds.discard)(gid)
            self.publish({"goalId":gid})

    def _process(self,folder,action):
        gid=folder.name
        if action is None:
            self.waiting.pop(gid,None)
            self.failures.pop(gid,None)
            self._note(gid,False)
            return
        if gid in self.waiting and self.waiting[gid]==action:
            return
        last,count,backoff=self.failures.get(gid,(None,0,0))
        if last!=action:
            count=0
        elif count>=3 or monotonic()<backoff:
            return
        require(self.available(self.manager))
        result=self.engine.invoke(action[0],"work",slot=self.plan["id"],goal=gid)
        if self.stop.is_set():
            return
        if result=="done":
            self.done.add(gid)
        elif result=="progress" and type(action[2]) is int:
            # Each signed wave must be consumed by the normal project host.
            # Never manufacture its successor or repeat a completed dispatch.
            self.waiting[gid]=action
        elif result=="wait":
            # The goal lock is busy or the new wave is not ready yet.
            self.failures[gid]=(action,count,monotonic()+1.5)
            return
        else:
            require(result=="progress")
        self.failures.pop(gid,None)
        self._note(gid,False)
        self.publish({"goalId":gid})

    def tick(self):
        self._links()
        private=self.data/"work"/"private"
        for folder in sorted(self.manager.wb.root.glob("g-*")):
            if self.stop.is_set() or self.workspace.retiring:
                return
            gid=folder.name
            if gid in self.done or not _GOAL.fullmatch(gid):
                continue
            batch=getattr(self.manager,"continuation",None)
            if batch is not None and not batch.ready(gid):
                continue
            action=None
            try:
                action=pending(folder,private)
                self._process(folder,action)
            except Exception as exc:
                if self.stop.is_set():
                    return
                last,count,_=self.failures.get(gid,(None,0,0))
                count=(count if last==action else 0)+1
                self.failures[gid]=(action,count,monotonic()+min(8,count*2))
                if count<=3:
                    logging.warning("Local program held %s (%s)",gid,type(exc).__name__)
                if count>=3:
                    self._note(gid,True)

    def run(self):
        while not self.stop.is_set():
            try:
                self.tick()
            except OSError:
                logging.warning("Local program inbox unavailable")
            self.stop.wait(0.6)


@contextmanager
def running(current,prior,*,publish=None):
    service=Service(current,prior,publish=publish)
    wb=service.manager.wb
    worker=threading.Thread(name="text-orders",target=service.run)
    service.check()
    wb.text_service=service
    try:
        service.resume_links()
        worker.start()
        yield service
    finally:
        service.stop.set()
        service.engine.close()
        if worker.ident is not None:
            worker.join()
        del wb.text_service

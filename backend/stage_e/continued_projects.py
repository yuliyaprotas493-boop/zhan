"""Desktop-owned supervision of explicit, closed batches, one project at a time."""
import logging
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
from typing import NamedTuple

from batch2_protocol import Refusal
from verification.review_sources import HEX, parse, require
from . import text_programs, work_order
from .project_continuation import Journal, capture, check_profile, grant_stamp, inbox_stamp, preview
from .project_shelf import Shelf

COMMAND="--installed-continued-project"


def _checked(item):
    return type(item) is str and HEX.fullmatch(item)


class Waiting(NamedTuple):
    inbox: str


class Supervisor:
    def __init__(self,current,prior):
        self.current=current
        self.seal=getattr(current.host.workbench,"trial",None)
        self.journal=Journal(current.desktop.profile,current.desktop.owner)
        self.booked=prior.plan["id"] if not current.personal else None
        self.worker=None
        self.lock=threading.Condition()
        self.closing=False
        self.channel=None
        self.active=None
        # The previous workspace always drains before its successor starts.
        # Do not persist wake hints across application restarts.
        self.parked=getattr(current.desktop,"parked",{})

    def start(self):
        if self.seal is None or not self.journal.exists():
            return
        if self.current.personal:
            self.current.info["watch"]=True
        try:
            waiting=[]
            retained={}
            entries=self.journal.entries()
            if self.current.personal and not entries:
                self.current.info.pop("watch",None)
            for item in entries:
                if item.phase!="granted" or item.id==self.booked:
                    continue
                old=self.parked.get(item.revision)
                if old and old[0]==item and item.package==self.seal.digest:
                    retained[item.revision]=old
                else:
                    waiting.append(item)
            self.parked.clear()
            self.parked.update(retained)
        except Exception as exc:
            logging.warning("Continuing grants unavailable (%s)",type(exc).__name__)
            return
        if waiting or self.parked:
            self.worker=threading.Thread(name="continued-projects",target=self._run,args=(waiting,))
            self.worker.start()

    def _disconnect(self):
        if self.channel is not None:
            try:
                self.channel.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def close(self):
        with self.lock:
            self.closing=True
            self._disconnect()
            self.lock.notify_all()
        if self.worker is not None and self.worker.ident:
            self.worker.join()

    def _scheduled(self,waiting):
        # Always finish the current round first. A project waiting for its
        # operators owns no worker, socket or project lock between arrivals.
        yield from waiting
        root=Shelf(self.journal.profile,"0"*32,lambda:False).root
        while True:
            with self.lock:
                if self.closing or not self.parked:
                    return
                self.lock.wait(timeout=2)
                if self.closing:
                    return
                rows=list(self.parked.values())
            try:
                allowed=check_profile(self.journal.profile,self.journal.owner)
            except Exception:
                allowed=False
            for item,stamp in rows:
                try:
                    if allowed and self.journal.live(item) and inbox_stamp(root/item.id/"project")==stamp:
                        continue
                except Exception:
                    pass  # The worker reopens and validates, or fails closed.
                with self.lock:
                    if self.closing:
                        return
                    if self.parked.pop(item.revision,None) is None:
                        continue
                yield item

    def _run(self,waiting):
        for item in self._scheduled(waiting):
            with self.lock:
                if self.closing:
                    return
                self.active=item.revision
            try:
                outcome="attention"
                try:
                    require(item.package==self.seal.digest)
                    check_profile(self.journal.profile,self.journal.owner)
                    text_programs._seal(self.seal)
                    outcome=self._launch(item)
                except Exception as exc:
                    logging.warning("Continuing project needs a check (%s)",type(exc).__name__)
                with self.lock:
                    if self.closing:
                        return
                    if isinstance(outcome,Waiting):
                        if self.journal.live(item):
                            # The final observation may have increased the number
                            # returned. Preserve the refreshed row, never a stale one.
                            latest=self.journal.current(item.id)
                            if latest and latest.revision==item.revision and latest.phase=="granted":
                                self.parked[item.revision]=(latest,outcome.inbox)
                        continue
                    returned=item.orders if outcome=="returned" else item.returned
                    phase="returned" if outcome=="returned" else "attention"
                    self.journal.update(item,phase,returned)
            except Exception as exc:
                logging.warning("Could not record continuing status (%s)",type(exc).__name__)
            finally:
                with self.lock:
                    self.active=self.channel=None
                    self.lock.notify_all()

    def _launch(self,item):
        with text_programs._pair() as (parent,child), TemporaryDirectory(
                dir="/tmp",prefix="zhan-continued-") as scratch:
            with self.lock:
                if self.closing or not self.journal.live(item):
                    return "retired"
                self.channel=parent
                job=dict(profile=str(self.journal.profile),slot=item.id,revision=item.revision,
                         owner=self.journal.owner,package=self.seal.digest,channel=child.fileno())
                process=subprocess.Popen([sys.executable,"-IB",str(self.seal.root/"start.py"),COMMAND],
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    pass_fds=(child.fileno(),),start_new_session=True,cwd=scratch,
                    env={"LC_ALL":"C.UTF-8","PATH":"/usr/bin:/bin"})
            # Workspace shutdown closes the channel, but the parent retains the
            # directory lock until this process drains its synchronous writes.
            with process:
                child.close()
                raw,_=process.communicate(work_order.encoded(job))
            require(process.returncode==0 and 0<len(raw)<=512)
            reply=parse(raw)
            if set(reply)=={"status","inbox"} and reply["status"]=="waiting":
                require(_checked(reply["inbox"]))
                return Waiting(reply["inbox"])
            require(set(reply)=={"status"} and reply["status"] in ("returned","retired","attention"))
            return reply["status"]

    def listing(self):
        require(self.current.personal and self.current.authorize())
        with self.lock:
            rows=self.journal.entries()
            items=[]
            for row in rows:
                view=row.view(self.active)
                if row.revision in self.parked and view["phase"]=="queued" and row.returned<row.orders:
                    view["phase"]="waiting"
                items.append(view)
            return dict(items=items,blocked=0)

    def stop(self,body):
        require(self.current.personal and self.current.authorize())
        require(body.keys()=={"session","id","revision"} and body["session"]==self.current.session
                and _checked(body["id"]) and _checked(body["revision"]))
        self.withdraw(body["id"],body["revision"])
        return self.listing()

    def withdraw(self,slot,revision=None,*,expected=None):
        with self.lock:
            item=self.journal.current(slot)
            require(expected is None or grant_stamp(item)==expected)
            if revision is None:
                # An ordinary foreground reopen takes over from the old grant.
                if item is None or item.phase not in ("granted","attention"):
                    return
                revision=item.revision
            self.journal.stop(slot,revision,expected=expected)
            if self.parked.pop(revision,None) is not None:
                self.lock.notify_all()
            if self.active==revision:
                self._disconnect()
                if not self.lock.wait_for(lambda:self.active!=revision,timeout=110):
                    raise Refusal("CONTINUED_PROJECT_DRAINING")

    def _snapshot(self):
        current=self.current
        require(not current.personal and self.booked and current.authorize()
                and current.host.changes.commissioned)
        batch=capture(self.journal.profile,self.journal.owner,self.seal,self.booked)
        require(batch.data/"samples"==current.host.project
                and batch.relay==(not current.host.changes.local_text))
        current.authorize()
        return batch

    def offer(self):
        return dict(offer=preview(self._snapshot(),self.current.session))

    def handoff(self,body):
        relay=not self.current.host.changes.local_text
        keys={"session","preview","relay"} if relay else {"session","preview"}
        require(body.keys()==keys and (not relay or body["relay"] is True) and body["session"]==self.current.session
                and _checked(body["preview"]))
        batch=self._snapshot()
        view=preview(batch,self.current.session)
        require(view and view["preview"]==body["preview"])
        self.current.authorize()
        self.journal.issue(batch,self.seal.digest)

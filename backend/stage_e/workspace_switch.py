"""Exclusive workspace handoff for the installed local application.

One launcher and one current HTTP server at a time. A separate continuing
permission may finish existing work without a server. Browser handoffs wait
for a new one-use link and never receive an owner key.
"""
from contextlib import contextmanager, nullcontext
from copy import copy
import os
import secrets
import sqlite3
import sys
import threading

from batch2_protocol import Refusal, digest
from verification.review_sources import HEX, require
from . import browser_launch, session_reuse
from .personal_space import _sealed
from .project_shelf import Shelf

ROUTE = "/api/stage-e/project-shelf"
CREATE = ROUTE+"/create"
_FAILURES = (OSError, Refusal, ValueError, KeyError, TypeError, RuntimeError, sqlite3.Error, SystemExit)


def _form_digest(preview):
    return digest({k:v for k,v in preview.items() if k!="preview"})


class _Transition:
    def __init__(self, data=None, plan=None):
        self.data, self.plan = data, plan
        self.focus=None
        self.origin=None
        self.commission=None
        self.failed = False
        self.ready = threading.Event()
        self.link = None

    def deliver(self, link):
        self.link=link
        self.ready.set()

    def back(self, *, failed):
        self.data=self.plan=self.focus=self.origin=self.commission=None
        self.failed=failed


class Desktop:
    def __init__(self, profile):
        self.profile=profile
        self.owner=None
        self.pending=None
        self.ports=set()
        self.shelf=None
        self.parked={}

    def run(self, a, seal, serve):
        """A failed project startup may return to the same confirmed private desk."""
        try:
            while True:
                shift=self.pending
                opts=copy(a)
                if shift:
                    self.check_owner()
                    opts.port=0
                    opts.browser=opts.link=False
                    opts.data=shift.data or self.profile
                    opts.from_personal=self.profile if shift.data else None
                    if shift.data:
                        # Remount the selected console only after returning to the private desk.
                        opts.legacy_source=None
                        opts.orca_evidence_sha256=None
                        opts.orca_replay_sha256=None
                        # The private desk's second engine, quota queries and inboxes
                        # have no grant in a project. Keep them only on a.
                        opts.chat_alternate=None
                        opts.crew_local=opts.crew_calls=None
                        opts.quota_provider=None
                        opts.local_approvals=False
                        opts.feishu_state=opts.feishu_target=opts.issue_policy=opts.issue_target=None
                try:
                    serve(opts,seal,self)
                except _FAILURES:
                    if not shift or self.pending is not shift or not shift.data:
                        raise
                    print("工程暂时无法打开。请在个人空间核对原项目、文件和授权。",file=sys.stderr)
                    shift.back(failed=True)
                    continue
                if not self.pending:
                    return
        finally:
            if self.pending:
                self.pending.deliver(None)

    def check_owner(self):
        identity=digest(_sealed(self.profile))
        if self.owner is None:
            self.owner=identity
        require(self.owner==identity, "个人空间已变化。")
        return True

    def recheck_target(self, data, personal):
        """Called with both directory locks, before opening a project or a queue."""
        self.check_owner()
        shift=self.pending
        require(shift and shift.data==data and shift.plan)
        shelf=Shelf(self.profile,secrets.token_hex(16),personal.check_discussion_grant)
        key=shift.plan["id"]
        require(shelf.location(key)==data and _form_digest(shelf.inspect(key))==_form_digest(shift.plan),
                "工程已经变化，请重新核对。")
        if shift.commission is not None and shift.commission.first:
            require(not os.path.lexists(data/"work"),"新工程已在其他地方启动，请先查看原单。")
        if shift.origin is not None:
            from .project_follow_up import resolve
            require(resolve(personal.deliberations,data,shift.plan,shift.origin)==shift.focus)
            shift.origin=None
        self.shelf=shelf

    def mark_started(self):
        if self.pending and self.pending.data:
            self.shelf.mark_started(self.pending.plan["id"])
        self.shelf=None

    @property
    def collecting(self):
        return (self.pending is not None and self.pending.commission is not None
                and self.pending.commission.previous is not None)

    @contextmanager
    def active(self, server, host, open_browser, link):
        """Run after opening the host, but before accepting a browser command."""
        self.check_owner()
        require(server.server_port not in self.ports, "本次连接的地址已使用。")
        self.ports.add(server.server_port)
        prior=self.pending
        current=_Workspace(self,server,host,prior)
        current.authorize()
        host.workbench.project_shelf=current
        server.desktop_turn=current
        def ready(url):
            self.pending=None
            prior.deliver(url)
        try:
            programs=nullcontext()
            if getattr(getattr(host,"changes",None),"local_text",False):
                from .text_service import running
                current.info["continueWork"]=True
                current.info["versioning"]=True
                if "basedOn" in prior.plan:
                    current.info["basedOn"]=prior.plan["basedOn"]
                programs=running(current,prior)
            elif (not current.personal and current.continuations.seal is not None
                    and getattr(getattr(host,"changes",None),"commissioned",False)):
                current.info["relayWork"]=True
            if not self.collecting:
                current.continuations.start()
            with programs:
                if prior and prior.commission is not None:
                    from .project_commission import submit
                    current.info["focusGoal"]=submit(current,prior)
                    if self.collecting:
                        # The browser is still waiting on its original switch.
                        # Drain the project locks first. Only the new personal
                        # workspace may publish a link and start this grant.
                        prior.back(failed=False)
                        yield False
                        return
                    prior.commission=None
                with browser_launch.launch_browser(server,host,open_browser,link=link,
                                                   handoff=ready if prior else None):
                    yield
        finally:
            current.retired=True
            current.close()
            current.continuations.close()
            session_reuse.end_local_workspace()
            del host.workbench.project_shelf


class _Workspace:
    def __init__(self,desktop,server,host,prior):
        self.desktop,self.server,self.host=desktop,server,host
        self.gate=threading.Condition()
        self.busy=0
        self.streams=0
        self.closing=False
        self.retiring=False
        self.retired=False
        self.session=secrets.token_hex(16)
        self.personal=getattr(host,"personal_space",False) is True
        require(self.personal==(not prior or not prior.data))
        from .continued_projects import Supervisor
        self.continuations=Supervisor(self,prior)
        self.info=dict(mode="personal" if self.personal else "project",session=self.session)
        if self.personal:
            self.shelf=Shelf(desktop.profile,self.session,self.authorize)
            self.info["followUps"]=True
            if self.continuations.seal is not None:
                self.info["commission"]=True
                self.info["delegate"]=True
            if prior and prior.failed:
                self.info["unavailable"]=True
        else:
            self.info["title"]=prior.plan["title"]
            if prior.focus is not None:
                self.info["focusGoal"]=prior.focus
            intake=host.workbench.personal_intake
            require(intake.data==prior.data)
            intake.project=f"{self.info['title']} · {host.scope['project_id']}"
            print(f"工程数据目录　{intake.data}",file=sys.stderr)

    def authorize(self):
        if self.retired:
            raise Refusal("OWNER_GRANT_REVOKED")
        self.desktop.check_owner()
        if (self.host.rehearsal is not False or not browser_launch._eligible(self.host)
                or self.server.stage_e_project_host is not self.host
                or self.host.workbench.project_host is not self.host):
            raise Refusal("OWNER_GRANT_REVOKED")
        return True

    def request(self, handler, action):
        # GET events has no write transaction. It stays subscribed if a
        # competing switch request is rejected before the handoff commits.
        stream=handler.command=="GET" and handler.path.partition("?")[0]=="/api/stage-e/events"
        with self.gate:
            if self.closing or self.retired:
                return handler._send(409,dict(error="正在切换工作区。", switchBusy=True))
            self.busy+=1
            self.streams+=int(stream)
        try:
            return action()
        finally:
            with self.gate:
                self.busy-=1
                self.streams-=int(stream)
                self.gate.notify_all()

    def close(self):
        self.closing=True
        self.retiring=True
        self.server.stage_e_hub.publish(None)

    def _prepare(self, action, body):
        self.authorize()
        if not self.personal:
            if action=="versions/create" and self.info.get("versioning") is True:
                from .project_versions import prepare
                return _Transition(*prepare(self,body,commit=True))
            require((action=="return" and body==dict(session=self.session)) or
                    (action=="continue" and (self.info.get("continueWork") is True or
                                             self.info.get("relayWork") is True)))
            # A revoked personal desk must not take down a still-authorized
            # project. Check the live target before retiring this workspace.
            if self.host.workbench.personal_intake.book.authorize() is not True:
                raise Refusal("DISCUSSION_GRANT_REVOKED")
            return _Transition()
        if action.startswith("commissions/") and self.info.get("commission") is True:
            from .project_commission import SUBMISSIONS, prepare
            require(action in SUBMISSIONS)
            data,plan,selection=prepare(self,action,body)
            require(data==self.shelf.location(plan["id"]))
            shift=_Transition(data,plan)
            shift.commission=selection
            self.continuations.withdraw(plan["id"],expected=selection.expected)
            return shift
        if action=="create":
            require(body.keys()=={"form","preview","contents"})
            plan=self.shelf.preview(body["form"])
            require(plan["preview"]==body["preview"],"开项信息已变化。")
            data=self.shelf.create(body["form"],body["preview"],body["contents"])
        else:
            require(action=="reopen" and body.keys() in ({"id","preview"},{"id","preview","link"}) and
                    type(body["id"]) is str and HEX.fullmatch(body["id"]))
            plan=self.shelf.inspect(body["id"])
            require(plan["preview"]==body["preview"],"工程已变化。")
            data=self.shelf.reopen(body["id"],body["preview"])
        require(data==self.shelf.location(plan["id"]))
        shift=_Transition(data,plan)
        if action=="reopen":
            if "link" in body:
                from .project_follow_up import resolve
                shift.focus=resolve(self.host.deliberations,data,plan,body["link"])
                shift.origin=body["link"]
            self.continuations.withdraw(plan["id"])
        return shift

    def _switch(self, action, body):
        with self.gate:
            if self.closing or not self.busy or self.desktop.pending:
                raise Refusal("WORKSPACE_SWITCH_BUSY")
            self.closing=True
            try:
                if not self.gate.wait_for(lambda:self.busy==self.streams+1,timeout=20):
                    raise Refusal("WORKSPACE_SWITCH_BUSY")
                dialogue=getattr(self.host,"dialogue",None)
                if dialogue:
                    dialogue.ensure_idle()
                shift=self._prepare(action,body)
                self.authorize()
                if action=="continue":
                    self.continuations.handoff(body)
                self.desktop.pending=shift
            except BaseException:
                self.closing=False
                raise
            self.close()
            # Wake established event streams only after successful validation.
            # Retirement sends no data. A stalled socket cannot hold the desk
            # forever or change the authorization of the next workspace.
            self.gate.wait_for(lambda:self.busy==1,timeout=20)
        # shutdown runs on the authenticated request thread. The launcher
        # unwinds the old workers, identities and locks before starting its peer.
        self.server.shutdown()
        if not shift.ready.wait(120) or not shift.link:
            raise OSError("workspace handoff incomplete")
        return dict(launch=shift.link)

    def handle(self,path,body,*,progress=False):
        self.authorize()
        action=path[len(ROUTE)+1:]
        if progress:
            require(body is None and action=="follow-ups")
        if body is None:
            if action=="continuation" and (self.info.get("continueWork") is True or self.info.get("relayWork") is True):
                return self.continuations.offer()
            if not self.personal:
                raise Refusal("PERSONAL_SHELF_REQUIRED")
            if action=="continuations" and self.info.get("watch") is True:
                return self.continuations.listing()
            if action=="follow-ups" and self.info.get("followUps") is True:
                from .project_follow_up import listing
                return listing(self,progress=progress)
            if path==ROUTE:
                return self.shelf.list()
            if HEX.fullmatch(action):
                return self.shelf.inspect(action)
            raise KeyError(path)
        require(type(body) is dict)
        if self.info.get("commission") is True and action.startswith("commissions/"):
            from .project_commission import PREVIEWS,SUBMISSIONS,prepare
            if action in PREVIEWS:
                return prepare(self,action,body)
            if action in SUBMISSIONS:
                return self._switch(action,body)
        if self.info.get("versioning") is True:
            if action.startswith("worktrees/"):
                from .project_worktrees import handle
                return handle(self,action[len("worktrees/"):],body)
            if action=="versions/preview":
                from .project_versions import prepare
                return prepare(self,body)
            if action=="versions/create":
                return self._switch(action,body)
        if action=="continuations/stop" and self.info.get("watch") is True:
            return self.continuations.stop(body)
        if action=="programs" and self.personal:
            from .text_programs import enroll
            require(body==dict(session=self.session))
            self.shelf.programs=enroll(self.host.workbench.trial,self.desktop.profile,
                                       self.desktop.owner,self.authorize)
            return self.shelf.programs
        if action=="preview" and self.personal:
            require(body.keys()=={"form"})
            return self.shelf.preview(body["form"])
        require(action in (("create","reopen") if self.personal else ("return","continue")))
        return self._switch(action,body)


def run(a,seal,serve,default_space):
    """Only a packaged, interactive personal launch can offer the project shelf."""
    d=a.data
    enabled=bool(seal is not None and a.from_personal is None and a.source is None
                 and (d is None or ((a.link or a.browser) and
                      (not os.path.lexists(d) or os.path.lexists(d/"personal.json")))))
    if not enabled:
        return serve(a,seal)
    return Desktop(d or default_space()).run(a,seal,serve)

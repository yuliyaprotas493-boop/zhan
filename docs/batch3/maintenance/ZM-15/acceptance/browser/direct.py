"""Changes under test are observed through installed browser controls only."""
from exercise import *
SCOPE=SHELF+r"/commissions/engineering/(?:projects|preview|prepare)"
COMMIT=SHELF+r"/commissions/engineering/(?:open|create)"

class Direct(Exercise):
    @property
    def new(self):
        return self.r["mode"]=="new"
    @property
    def confirm(self):
        return NEW if self.new else EXISTING
    def start(self):
        if not self.new:
            self.group="register"
            self.view=self.legacy_register()
        self.group="setup"
        self.setup()
        expect(button(self.p.locator(".discussion"),ENTRY)).to_be_visible(timeout=12000)
    def selection(self,group,adverse=False):
        p=self.p
        self.group=group
        self.allowed=SCOPE
        seen=[]
        def collect(r):
            if r.request.method=="POST" and pathof(r).startswith(SHELF+"/"):
                seen.append(r)
        p.on("response",collect)
        try:
            self.click(ENTRY,button(p.locator(".discussion"),ENTRY))
            if group=="dispatch":
                expect(button(p,"新建工程" if self.new else TITLE)).to_be_visible(timeout=60000)
                self.r["selector"]=safe(p.get_by_role("dialog").last.inner_text())
                self.capture("selector")
            if self.new:
                self.click("新建工程")
                self.fillform(adverse)
                self.click(PREVIEW)
            else:
                self.click(TITLE)
            panel=self.checkpanel(self.confirm,True)
            assert seen and all(reply.ok for reply in seen)
            for reply in seen:
                payload=reply.request.post_data_json
                assert absent(json.dumps(payload,ensure_ascii=False).encode())
                assert "contents" not in payload and not any(base64.b64encode(x).decode() in json.dumps(payload) for x in FILES.values())
                self.r.setdefault("fields",{}).setdefault(group,[]).append(sorted(payload))
            review=seen[-1]
            preview=review.json()
            self.request=review.request.post_data_json
            self.view=preview.get("project",preview)
            self.checkview(self.view)
            assert preview.get("text",CURRENT)==CURRENT
            if self.new:
                self.checkform(self.request["form"])
                self.r["previewNoContents"]=True
                assert not self.projects()
            else:
                assert self.projects()[0].parent.name==self.view["id"]
                self.empty()
            assert not self.err
            if group=="cancel":
                if button(panel,"查看文件摘要").is_visible():
                    self.click("查看文件摘要",button(panel,"查看文件摘要"))
                for value in self.r["assets"].values(): expect(panel).to_contain_text(value)
                self.r["hashesVisible"]=True
            return panel
        finally:
            self.allowed=None
            p.remove_listener("response",collect)

    def cancel(self):
        panel=self.selection("cancel",adverse=self.new)
        self.click("取消",button(panel,"取消"))
        expect(button(self.p.locator(".discussion"),ENTRY)).to_be_visible(timeout=30000)
        expect(self.p.locator(".discussion")).to_contain_text(CURRENT)
        if self.new: assert not self.projects()
        else: self.empty()
        self.nogrant()
        self.r["cancelNoEffect"]=True

    def verify_post(self,sent):
        req=sent.request.post_data_json
        self.r.setdefault("fields",{})[self.group+"Submission"]=sorted(req)
        assert sent.ok and req["preview"]==self.view["preview"]
        assert all(req[k]==v for k,v in self.request.items())
        if self.new:
            self.checkcontent(req["form"],req["contents"])
            self.r["suppliedExactSources"]=True
        else:
            assert "contents" not in req and "form" not in req
        assert absent(json.dumps(req,ensure_ascii=False).encode())

    def dispatch(self,interrupt=False):
        p=self.p
        group="doubleAndDisconnect" if interrupt else "dispatch"
        panel=self.selection(group)
        before=self.origin
        self.drop=interrupt
        self.allowed_change=True
        self.allowed=COMMIT
        def opened(r): return r.request.method=="POST" and re.fullmatch(COMMIT,pathof(r))
        def changed(r): return r.ok and pathof(r)==API+"workspaces" and urlsplit(r.url).netloc!=before
        def detail(r): return r.ok and re.fullmatch(API+r"workspaces/g-[a-f0-9]{10}",pathof(r)) and urlsplit(r.url).netloc!=before
        try:
            if interrupt:
                with p.expect_event("requestfailed",predicate=lambda q: q.is_navigation_request() and pathof(q)=="/stage-e-genui.html",timeout=210000):
                    with p.expect_response(opened,timeout=190000) as sent:
                        self.click(self.confirm,button(panel,self.confirm),"confirm",double=True)
                assert self.r["navigationInterrupted"]
                self.verify_post(sent.value)
                self.r["doubleClick"]=True
                assert self.origin==before
                project,=self.projects()
                goal,=(project/"work/goals").glob("g-*")
                self.gid=goal.name
            else:
                with p.expect_response(changed,timeout=220000) as listing:
                    with p.expect_response(detail,timeout=210000) as task:
                        with p.expect_response(opened,timeout=190000) as sent:
                            self.click(self.confirm,button(panel,self.confirm),"confirm")
                self.verify_post(sent.value)
                self.gid=task.value.json()["id"]
                assert listing.value.json()["projectShelf"]["focusGoal"]==self.gid
                assert task.value.json()["text"]==CURRENT
                self.r["focusGoal"]=self.gid
                expect(p.get_by_role("dialog",name="详情",exact=True)).to_contain_text(CURRENT,timeout=60000)
                self.r["visibleTask"]=True
                self.capture("task")
                self.verify_ui()
                self.count()
                route=[label for kind,label in self.r["actions"][group] if kind in ("click","confirm")]
                assert route==S["direct"][self.r["mode"]]
                counts=self.r["counts"][group]
                assert counts["reselected"]==0 and counts["confirmations"]==1
            assert self.projects()[0].parent.name==self.view["id"]
            assert not any(op.startswith("personal-intake") for g,method,op,*rest in self.r["network"] if g==group)
            assert not self.err
        finally:
            self.allowed=None

    def candidate(self):
        assert self.r["revision"]!=S["baseline"]
        with self.session():
            self.start()
            self.cancel()
            self.dispatch()
        self.validate_order()
        self.restart()
        self.checkout()
    def change_in_second_tab(self):
        p=self.p
        group=self.group
        assert not urlsplit(p.url).fragment
        peer=p.context.new_page()
        try:
            self.p=peer
            self.group="modify"
            peer.goto(p.url,wait_until="commit")
            expect(button(peer,"工程项目")).to_be_visible(timeout=60000)
            self.revisit()
            self.revise(TEXT["later"])
            expect(peer.locator(".discussion")).to_contain_text(TEXT["later"])
            self.r["secondTabSavedRevision"]=True
        finally:
            peer.close()
            self.p=p
            self.group=group

    def stale(self):
        with self.session() as p:
            self.start()
            panel=self.selection("stale")
            self.change_in_second_tab()
            before=self.origin
            if button(p,self.confirm).is_visible():
                self.allowed=COMMIT
                try:
                    with p.expect_response(lambda r:r.request.method=="POST" and re.fullmatch(COMMIT,pathof(r)),timeout=90000) as reply:
                        self.click(self.confirm,button(panel,self.confirm),kind="confirm")
                    self.r["staleStatus"]=reply.value.status
                    assert not reply.value.ok
                finally:
                    self.allowed=None
            else:
                self.r["previewWithdrawn"]=True
            assert self.origin==before
            assert not self.projects() if self.new else self.empty()
            self.nogrant()
            assert not self.err
            self.r["staleNoDispatch"]=True
        self.group="restart"
        with self.session() as p:
            self.revisit(TEXT["later"])
            expect(p.locator(".discussion")).to_contain_text(TEXT["later"])
            if self.new:
                assert not self.projects()
                assert not self.open_shelf()
            else:
                self.empty()
            self.nogrant()
            self.r["staleNoDispatchAfterRestart"]=True

    def original_after_disconnect(self):
        self.group="restart"
        with self.session() as p:
            self.revisit()
            relation=p.locator(".discussion").get_by_role("region",name=TITLE,exact=True)
            expect(button(relation,"核对原工程")).to_be_visible(timeout=60000)
            project,=self.projects()
            with p.expect_response("**"+SHELF+"/"+project.parent.name,timeout=120000) as preview:
                self.click("核对原工程",button(relation,"核对原工程"))
            view=preview.value.json()
            self.checkview(view,limit=1)
            self.checkpanel("打开原单")
            with p.expect_response("**"+API+"workspaces/"+self.gid,timeout=210000) as detail:
                body=self.change("打开原单","reopen")
            assert body["id"]==project.parent.name and body["preview"]==view["preview"]
            assert detail.value.ok and detail.value.json()["id"]==self.gid
            expect(p.get_by_role("dialog",name="详情",exact=True)).to_contain_text(CURRENT,timeout=60000)
            self.verify_ui()
            self.r["reopenedOriginalFromNote"]=True
            self.capture("original")
        self.validate_order()
        self.r["stableAfterRestart"]=True

    def interrupted(self):
        with self.session():
            self.start()
            self.dispatch(interrupt=True)
        self.validate_order()
        self.original_after_disconnect()
        self.group="modify"
        with self.session() as p:
            self.revisit()
            self.revise(TEXT["later"])
            expect(p.locator(".discussion")).to_contain_text(TEXT["later"])
            self.r["changedAfterDispatch"]=True
        self.validate_order()
        self.checkout()
        self.r["sameOrderAfterEdit"]=True

    def controls(self):
        assert self.r["revision"]==S["baseline"]
        with self.session() as p:
            self.setup()
            self.group="cancel"
            assert not self.open_shelf()
            self.click("新建工程")
            self.fillform(True)
            reply=self.post(PREVIEW,SHELF+"/preview")
            assert reply.ok
            self.checkform(reply.request.post_data_json["form"])
            self.checkview(reply.json())
            panel=self.checkpanel(CREATE)
            self.click("查看文件摘要",button(panel,"查看文件摘要"))
            for value in self.r["assets"].values(): expect(panel).to_contain_text(value)
            self.r["hashesVisible"]=True
            self.change_in_second_tab()
            assert not self.projects()
            self.nogrant()
            self.r["sideEffectFree"]=True
        self.group="restart"
        with self.session() as p:
            self.revisit(TEXT["later"])
            expect(p.locator(".discussion")).to_contain_text(TEXT["later"])
            assert not self.projects()
            self.nogrant()
            self.r["editPersisted"]=True
    def drop_control(self):
        assert self.r["revision"]==S["baseline"]
        with self.session() as p:
            self.group="testDoubleDisconnect"
            assert not self.open_shelf(False)
            self.click("新建工程")
            self.fillform()
            preview=self.post(PREVIEW,SHELF+"/preview")
            assert preview.ok
            self.view=preview.json()
            self.request=preview.request.post_data_json
            self.checkview(self.view)
            self.checkform(self.request["form"])
            panel=self.checkpanel(CREATE)
            assert not self.projects()
            before=self.origin
            self.drop=True
            self.allowed_change=True
            self.allowed=SHELF+"/create"
            try:
                with p.expect_event("requestfailed",predicate=lambda q: q.is_navigation_request() and pathof(q)=="/stage-e-genui.html",timeout=210000):
                    with p.expect_response(lambda r:r.request.method=="POST" and pathof(r)==SHELF+"/create",timeout=190000) as sent:
                        self.click(CREATE,button(panel,CREATE),double=True)
                assert self.r["navigationInterrupted"] and self.origin==before
                self.verify_post(sent.value)
                self.r["doubleClick"]=True
                self.empty()
            finally:
                self.allowed=None
        self.group="restart"
        with self.session() as p:
            item,=self.open_shelf(False)
            assert item["title"]==TITLE and item["id"]==self.view["id"]==self.projects()[0].parent.name
            self.empty()
            self.nogrant()
            self.r["coldOneEmptyProject"]=True

"""ZM-15 independent black-box check of an installed production package."""
import argparse, os, sys, re, json, base64, hashlib, subprocess, sqlite3, traceback
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import contextmanager, closing
from urllib.parse import urlsplit
from zipfile import ZipFile
from playwright.sync_api import sync_playwright,expect
from time import monotonic, sleep
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'scripts'))
from test_zhan_personal_start import desktop
from test_zhan_project_switch import button, API, SHELF, CREATE, BACK, RESTART
from test_zhan_project_kit import wait_for
def sha(data): return hashlib.sha256(data).hexdigest()
def read(file): return json.loads(file.read_bytes())
FROZEN=HERE/'frozen.json'
H='e5aa008d9c7fa7b5dbd27fb9431173d96b99e2fa4ae348fc53ec8c454c5ac7b2'
assert sha(FROZEN.read_bytes())==H and not sys.flags.optimize
S=read(FROZEN)
TITLE=S["title"]
TEXT=S["markers"]
FILES={k:v.encode() for k,v in S['files'].items()}
CURRENT=TEXT["current"]
FORBID=[TEXT[name] for name in ("old","other","discussion","later")]
PUBLIC={"engineer":"工程作者公开身份","reviewer":"独审员公开身份"}
INTAKE=API+"personal-intake"
NEW="授权新建并交办"
EXISTING="打开并交办"
ENTRY="交给受托工程"
OPEN="确认打开工程"
PREVIEW="核对授权范围"
ISSUE="交办这句话"
def absent(raw):
    return not any(v.encode() in raw or json.dumps(v)[1:-1].encode() in raw for v in FORBID)
def safe(s):
    assert not re.search(r'http[s]?://|127\.0\.0\.1|#launch|/tmp/|/home/|/workspace/|BEGIN .*PRIVATE|[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])(?<!EXEMPT)', re.sub('[0-9a-f]{64}', '', s))
    return s
def pathof(r): return urlsplit(r.url).path
def description(path):
    if path.startswith(INTAKE+"/"): return "personal-intake/selected"
    if path.startswith(API+"deliberations/"): return "deliberations/events"
    return re.sub(r'[0-9a-f]{16,}', 'id', path.removeprefix(API))
def tree(root):
    return {p.relative_to(root).as_posix():p.read_bytes() for p in root.rglob("*") if p.is_file()}
def known_members(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())
def getlabel(loc):
    return loc.get_attribute("aria-label") or loc.inner_text().strip()
def validate(app,revision,package):
    archive,=app.parent.parent.glob("*.zip")
    assert sha(archive.read_bytes())==package
    with ZipFile(archive) as z:
        actual=set()
        for name in z.namelist():
            if z.getinfo(name).is_dir(): continue
            p=(app.parent.parent/name).resolve()
            assert p.is_relative_to(app.parent) and p.read_bytes()==z.read(name)
            actual.add(p)
        assert {p for p in app.parent.rglob("*") if p.is_file()}==actual
    manifest=read(app.parent/"manifest.json")
    assert all(os.access(app.parent/name,os.X_OK) for name in manifest["binaries"])
    assert os.access(app,os.X_OK)
    return sha((app.parent/"manifest.json").read_bytes())

class Exercise:
    def __init__(self,app,home,browser,record):
        self.app,self.home,self.browser,self.r=app, home, browser, record
        self.env=dict(HOME=str(home),TMPDIR=str(home),PATH=os.defpath,LANG="C.UTF-8")
        self.source=home/"source"
        self.data=home/".local/share/zhan"
        self.personal=self.data/"personal"
        self.origin=None
        self.err=[]
        self.allowed=None
        self.group="setup"
        self.watches=[]
        self.allowed_change=False
        self.drop=False
        self.r.update(assets={key:sha(raw) for key,raw in FILES.items()},actions={},network=[],sessions=[])
        for key,raw in FILES.items():
            (self.source/key).parent.mkdir(exist_ok=True,parents=True)
            (self.source/key).write_bytes(raw)
        check=self.cli("check")
        assert check["revision"]==record["revision"]
        self.paths={role:Path(self.cli("identity","--role",role,"--home",home/role,
                                     "--member","fixture-"+role,"--family","test-"+role)["public"])
                     for role in PUBLIC}
        assert all(path.name=="public.json" and path.resolve().is_relative_to(home) for path in self.paths.values())
        self.pub={k:read(v) for k,v in self.paths.items()}
        assert self.pub["engineer"]["public_key"]!=self.pub["reviewer"]["public_key"]
        self.r["publicIdentitySha256"]={k:sha(v.read_bytes()) for k,v in self.paths.items()}

    def cli(self,action,*args):
        assert action in {"check","orders","identity","checkout"}
        proc=subprocess.run([sys.executable,"-IB",self.app,action,*args],capture_output=True,env=self.env,cwd=self.home,timeout=180)
        assert proc.returncode==0
        return json.loads(proc.stdout)

    def guard(self,route):
        req=route.request
        u=urlsplit(req.url)
        if (u.scheme=="http" and re.fullmatch(r"127\.0\.0\.1:[1-9]\d{0,4}",u.netloc)
            and not u.fragment and (not u.query or u.query=="view=progress" and u.path==SHELF+"/follow-ups")):
            if self.allowed_change and u.netloc!=self.origin and u.path=="/stage-e-genui.html" and req.is_navigation_request() and req.method=="GET":
                if self.drop:
                    self.r["navigationInterrupted"]=True
                    return route.abort("internetdisconnected")
                self.origin=u.netloc
                self.allowed_change=False
            if u.netloc==self.origin:
                if req.method in ("GET","HEAD"):
                    if u.path.startswith((SHELF,INTAKE)):
                        self.r["network"].append([self.group,"GET",description(u.path)])
                    return route.continue_()
                if req.method=="POST" and u.path.startswith(API):
                    if u.path==API+"launch" or self.allowed and re.fullmatch(self.allowed,u.path):
                        self.r["network"].append([self.group,"POST",description(u.path)])
                        if self.group not in ("setup","modify") and u.path!=API+"launch":
                            if not absent((req.post_data or '').encode()):
                                self.err.append("unexpected-note")
                                return route.abort()
                        return route.continue_()
        self.err.append("blocked-request")
        return route.abort()

    def watch(self,p):
        p.set_default_timeout(45000)
        p.on("pageerror",lambda e:self.err.append("pageerror"))
        p.on("dialog",lambda d:(self.err.append("unexpected-modal"), d.dismiss()))
        p.on("response",self.observe)
    def observe(self,response):
        if response.request.method=="POST":
            self.r["network"].append([self.group,"response",description(pathof(response)),response.status])

    @contextmanager
    def session(self):
        marker={}
        self.r['sessions'].append(marker)
        self.allowed_change=False
        self.drop=False
        with desktop(self.app,self.home,marker,cold=False,default_data=True) as link:
            self.origin=urlsplit(link).netloc
            width=self.r["width"]
            context=self.browser.new_context(viewport=dict(width=width,height=844),has_touch=width<800,is_mobile=width<800,
                                             service_workers="block",timezone_id="Asia/Shanghai")
            context.route("**/*",self.guard)
            context.route_web_socket("**/*",lambda ws:(self.err.append("WS"),ws.close()))
            context.on("page",self.watch)
            self.p=p=context.new_page()
            try:
                with p.expect_response("**"+API+"launch",timeout=60000) as launch:
                    p.goto(link,wait_until="commit")
                assert launch.value.ok
                expect(button(p,"工程项目")).to_be_visible(timeout=60000)
                assert "#" not in p.url
                assert p.evaluate('async()=> (await fetch("/api/stage-e/integration")).json()').get("liveDispatch") is False
                marker["liveDispatch"]=False
                yield p
                assert not self.err
            except Exception:
                try:
                    if not p.is_closed() and "#" not in p.url:
                        text=p.locator("body").inner_text(timeout=1000).splitlines()
                        self.r["lastScreen"]=safe("\n".join(x for x in text if "/" not in x and len(x)<250))
                except Exception:
                    pass
                raise
            finally:
                context.close()
        assert marker["exit"]==0 and not self.browser.contexts
    def record(self,label,kind):
        self.r["actions"].setdefault(self.group,[]).append([kind,label])
    def click(self,label,target=None,kind="click",double=False):
        self.r["attempted"]=label
        print(self.group,label,flush=True)
        ctrl=target if target is not None else button(self.p,label)
        if double: ctrl.dblclick()
        else: ctrl.click()
        self.record(label,kind if not double else "double")
        self.r.pop("attempted",None)
    def post(self,label,path,target=None,kind="click"):
        assert self.allowed is None
        self.allowed=path
        try:
            with self.p.expect_response(lambda r:r.request.method=="POST" and re.fullmatch(path,pathof(r)) is not None,timeout=150000) as response:
                self.click(label,target,kind)
            return response.value
        finally:
            self.allowed=None
    def change(self,label,op,back=False):
        before=self.origin
        self.allowed_change=True
        with self.p.expect_response("**"+API+"launch",timeout=180000) as launch:
            sent=self.post(label,SHELF+"/"+op,kind="confirm")
            assert sent.ok
        assert launch.value.ok and before!=self.origin and not self.allowed_change
        assert "#" not in self.p.url
        if back: expect(button(self.p,"工程项目")).to_be_visible(timeout=60000)
        else: expect(self.p.get_by_text("任务",exact=True).first).to_be_visible(timeout=60000)
        return sent.request.post_data_json
    def input(self,name,value,kind="fill"):
        loc=self.p.get_by_label(name,exact=True)
        if kind=="fill": loc.fill(value)
        else: loc.set_input_files(value)
        self.record(name,kind)
    def capture(self,stage):
        assert not urlsplit(self.p.url).fragment
        assert self.p.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        visible=self.p.locator("body").inner_text()
        assert not re.search(r"http[s]?://|127[.]0[.]0[.]1|#launch|/tmp/|/home/|/workspace/|BEGIN .*PRIVATE",visible)
        img=self.p.screenshot(type="png")
        path=HERE/self.r["revision"][:8]/(self.r["report"]+"-"+stage+".png")
        if path.exists():
            assert sha(path.read_bytes())==sha(img)
        else:
            with path.open("xb") as fd: fd.write(img)
        self.r.setdefault("images",{})[path.name]=sha(img)

    def count(self):
        self.r["counts"]={group:dict(clicks=sum(k in ("click","confirm") for k,_ in items),
                                    confirmations=sum(k=="confirm" for k,_ in items),
                                    reselected=sum(v==CURRENT and k=="click" for k,v in items),
                                    fields=sum(k in ("fill","directory","public") for k,v in items))
                          for group,items in self.r["actions"].items()}

    def note(self,text):
        self.click("说说我的想法" if text==TEXT["other"] else "记一件事")
        self.p.locator("textarea:visible").fill(text)
        event=self.post("仅讨论",API+"deliberations")
        assert event.ok and event.json()["actionAllowed"] is False
        expect(self.p.locator(".discussion")).to_contain_text(text,timeout=60000)
    def revise(self,text):
        self.click("修改想法")
        self.p.locator(".wish-editor textarea:visible").fill(text)
        event=self.post("按新方向考虑",API+r"deliberations/[^/]+/events")
        assert event.ok and event.json()["actionAllowed"] is False
        expect(self.p.locator(".discussion")).to_contain_text(text,timeout=60000)
        expect(self.p.locator(".wish-editor")).to_have_count(0,timeout=30000)
    def revisit(self,text=CURRENT):
        card=self.p.locator(".mv9-task-section .wish-row").filter(has_text=text)
        expect(card).to_have_count(1,timeout=40000)
        if card.get_attribute("aria-expanded")=="false":
            self.click(text,card)
        self.click("查看讨论")
        expect(self.p.locator(".discussion")).to_contain_text(text,timeout=30000)
    def setup(self):
        self.note(TEXT["other"])
        self.click("返回工作台")
        self.note(TEXT["old"])
        self.revise(CURRENT)
        self.click("添加做法")
        self.p.locator(".wish-editor textarea:visible").fill(TEXT["discussion"])
        reply=self.post("加入比较",API+r"deliberations/[^/]+/events")
        assert reply.ok and reply.json()["actionAllowed"] is False
        expect(self.p.locator(".discussion")).to_contain_text(TEXT["discussion"],timeout=30000)
        self.click("返回工作台")
        self.revisit()
        discussion=self.p.locator(".discussion")
        expect(discussion).to_contain_text(TEXT["discussion"])
        self.r["detailButtons"]=discussion.get_by_role("button").all_inner_texts()
        self.r["saved"]=dict(revised=True,discussion=True,other=True)
        assert not any(m=="GET" and a.startswith(("personal-intake","project-shelf")) and a!="project-shelf/follow-ups"
                       for group,m,a,*_ in self.r["network"] if group=="setup")
        self.group="dispatch"
        if self.r["scenario"] in ("baseline","candidate"): self.capture("detail")
    def fillform(self,adverse=False):
        p=self.p
        self.input("项目名称",TITLE)
        expect(p.get_by_label("工单上限",exact=True)).to_have_value("1")
        self.r["defaultLimit"]=1
        self.input("工单上限","2")
        self.input("选择源码目录",self.source,"directory")
        self.input(PUBLIC["engineer"],self.paths["engineer"],"public")
        if adverse:
            failures=[]
            for case in ["missing-reviewer","author-as-reviewer"]:
                count=len([entry for entry in self.r["network"] if entry[1]=="POST"])
                if case=="author-as-reviewer": self.input(PUBLIC["reviewer"],self.paths["engineer"],"public")
                self.click(PREVIEW)
                alert=p.get_by_role("alert").first
                expect(alert).to_be_visible()
                failures.append([case,safe(alert.inner_text())])
                assert len([entry for entry in self.r["network"] if entry[1]=="POST"])==count and not self.err
                assert not self.projects()
            self.r["identityRefusals"]=failures
        self.input(PUBLIC["reviewer"],self.paths["reviewer"],"public")
    def projects(self):
        return sorted(self.data.glob("zhan-projects-*/*/project"))
    def checkform(self,form):
        assert set(form)=={"title","engineer","reviewer","orders","files"}
        assert all(form[k]==self.pub[k] for k in PUBLIC)
        assert form["title"]==TITLE and form["orders"]==2 and len(form["files"])==len(FILES)
        assert {f["path"]:f for f in form["files"]}=={k:dict(path=k,size=len(v),sha256=sha(v)) for k,v in FILES.items()}
    def checkcontent(self,form,values):
        assert len(values)==len(FILES)
        assert all(base64.b64decode(item,validate=True)==FILES[f["path"]] for f,item in zip(form["files"],values))
    def checkview(self,view,limit=2):
        assert all(view[k]==self.pub[k] for k in PUBLIC)
        assert view["title"]==TITLE and view["orders"]==2 and view["remaining"]==limit
        assert {f["path"]:f["sha256"] for f in view["files"]}==self.r["assets"]
        self.r["balanceAt"+self.group.capitalize()]=limit
    def checkpanel(self,label,current=False):
        p=self.p
        expect(button(p,label)).to_be_visible(timeout=60000)
        panel=p.get_by_role("dialog").last
        text=panel.inner_text()
        self.r["panelAt"+self.group.capitalize()]=safe(text)
        assert TITLE in text and all(self.pub[role][key] in text for role in PUBLIC for key in ("public_key","member"))
        assert all(path in text for path in FILES)
        if current: assert CURRENT in text and absent(text.encode())
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert panel.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
        if self.group=="dispatch":
            self.capture("authorization")
            button(panel,label).scroll_into_view_if_needed()
            self.capture("authorization-end")
        if self.group=="restart" and self.r["scenario"]=="interrupted":
            self.capture("reopen")
        return panel
    def empty(self):
        assert len(self.projects())==1
        project,=self.projects()
        assert project.resolve().is_relative_to(self.home)
        orders=self.cli("orders","--data",project)
        assert orders=={"goals":[],"limit":2}
        assert not list((project/"work/goals").glob("g-*"))
        self.r.setdefault("empty",{})[self.group]=orders
        return project
    def open_shelf(self,detail=True):
        p=self.p
        with p.expect_response("**"+SHELF,timeout=120000) as listing:
            self.click("工程项目",button(p.locator(".discussion") if detail else p,"工程项目"))
        assert listing.value.ok and listing.value.json()["blocked"]==0
        return listing.value.json()["items"]
    def legacy_register(self,detail=False):
        assert not self.open_shelf(detail)
        self.click("新建工程")
        self.fillform()
        resp=self.post(PREVIEW,SHELF+"/preview")
        assert resp.ok
        form=resp.request.post_data_json["form"]
        assert set(resp.request.post_data_json)=={"form"}
        self.checkform(form)
        view=resp.json()
        self.checkview(view)
        self.checkpanel(CREATE)
        assert not self.projects()
        self.r["previewNoContents"]=True
        sent=self.change(CREATE,"create")
        assert sent["preview"]==view["preview"] and sent["form"]==form
        self.checkcontent(form,sent["contents"])
        self.r["suppliedExactSources"]=True
        project=self.empty()
        assert project.parent.name==view["id"]
        if not detail:
            self.click("菜单与对话")
            self.click("返回个人空间")
            self.change(BACK,"return",True)
        return view
    def legacy_open(self,view):
        item,=self.open_shelf()
        assert item["id"]==view["id"] and item["title"]==TITLE
        with self.p.expect_response("**"+SHELF+"/"+view["id"],timeout=120000) as preview:
            self.click(TITLE)
        current=preview.value.json()
        self.checkview(current)
        self.checkpanel(RESTART)
        assert self.change(RESTART,"reopen")==dict(id=item["id"],preview=current["preview"])
        self.empty()
    def legacy_issue(self):
        p=self.p
        expect(button(p,"从个人空间选择")).to_be_visible(timeout=60000)
        assert CURRENT not in p.locator("body").inner_text()
        with p.expect_response("**"+INTAKE) as listing:
            self.click("从个人空间选择")
        items=listing.value.json()["items"]
        assert sorted(item["title"] for item in items)==sorted((CURRENT,TEXT["other"]))
        item,=[item for item in items if item["title"]==CURRENT]
        assert item["revised"] is True
        self.r["pickerChoices"]=len(items)
        dlg=p.get_by_role("dialog",name="从个人空间选择")
        endpoint=INTAKE+"/"+item["ref"]
        with p.expect_response("**"+endpoint,timeout=120000) as reply:
            self.click(CURRENT,dlg.get_by_role("button",name=re.compile("标签计数忽略空字符串")))
        assert reply.value.ok
        preview=reply.value.json()
        assert preview["text"]==CURRENT and preview["remaining"]==2 and sorted(preview["paths"])==sorted(FILES)
        expect(button(dlg,ISSUE)).to_be_visible()
        text=dlg.inner_text()
        self.r["confirmation"]=safe(text)
        self.capture("reselect")
        assert CURRENT in text and absent(text.encode())
        assert all(self.pub[role]["member"] in text for role in PUBLIC)
        self.empty()
        result=self.post(ISSUE,endpoint,kind="confirm")
        assert result.ok and result.request.post_data_json==dict(preview=preview["preview"])
        self.gid=result.json()["id"]
        expect(button(p,"返回工作台")).to_be_visible(timeout=90000)
        expect(p.locator("body")).to_contain_text(CURRENT,timeout=60000)
        self.r["visibleTask"]=True
    def baseline(self):
        assert self.r["revision"]==S["baseline"]
        with self.session() as p:
            if self.r["mode"]=="existing":
                self.group="register"
                view=self.legacy_register()
            self.group="setup"
            self.setup()
            assert ENTRY not in self.r["detailButtons"]
            if self.r["mode"]=="existing":
                self.legacy_open(view)
            else:
                view=self.legacy_register(True)
            self.legacy_issue()
            self.verify_ui()
        self.validate_order()
        self.restart()
        self.checkout()
    def verify_ui(self):
        p=self.p
        assert re.fullmatch(r"g-[0-9a-f]{10}",self.gid)
        listing=p.evaluate('async()=> (await fetch("/api/stage-e/workspaces")).json()')
        details=listing["development"]
        assert details.get("localText",False) is False and details["commissioned"] is True and details["calls"]==0
        assert details["orders"]==2 and details["sources"]==3
        assert p.evaluate('async()=> (await fetch("/api/stage-e/integration")).json()').get("liveDispatch") is False
        self.r.update(commissioned=True,localText=False,calls=0,liveDispatch=False,goal=self.gid)
    def nogrant(self):
        path=self.personal/"continued-projects.sqlite3"
        if path.exists():
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
                assert db.execute("SELECT count(*) FROM grants").fetchone()==(0,)
        self.r["grants"]=0
    def validate_order(self):
        project,=self.projects()
        assert project.resolve().is_relative_to(self.home)
        stage=project/"work/goals"/self.gid
        wait_for(stage/"order-1.json",90)
        assert list((project/"work/goals").glob("g-*"))==[stage]
        assert list(stage.glob("order-*.json"))==[stage/"order-1.json"]
        for name in ("acceptance.json","decision-*.json","trial-*.json","verification-report.json","approved-plan.json","proposal-*.json"):
            assert not list(stage.glob(name))
        ref=read(stage/"order-1.json")
        assert re.fullmatch("[0-9a-f]{64}",ref)
        previous=self.r.setdefault("order",ref)
        assert previous==ref
        orders=self.cli("orders","--data",project)
        self.r.setdefault("orders",[]).append(orders)
        assert orders==dict(goals=[dict(goal=self.gid,stage="等待工程作者 · 第 1 轮")],limit=2)
        assert tree(self.source)==tree(project/"samples")==FILES
        assert all(read(project/(role+".json"))==self.pub[role] for role in PUBLIC)
        assert read(project/"work/authority.json")["rehearsal"] is False
        self.nogrant()
        with closing(sqlite3.connect((project/"work/goals/.requests.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
            counts={name:db.execute("SELECT count(*) FROM "+name).fetchone()[0] for name in
                    ("development_orders","development_returns","development_reuse")}
        assert counts==dict(development_orders=1,development_returns=0,development_reuse=0)
        self.r.setdefault("ledgers",[]).append(counts)
        scanned=0
        for f in project.rglob("*"):
            if not f.is_symlink() and f.is_file() and not re.search(r"[.]owner|private|[.]key|secret|[.]pem|[.]p12|[.]pfx",f.name,re.I):
                assert absent(f.read_bytes())
                scanned+=1
        self.r.update(ownerAccepted=False,independentReview=False,sourcesIntact=True,checkedProjectFiles=scanned,otherMarkersFound=False)
        return project
    def restart(self):
        self.group="restart"
        with self.session() as p:
            item,=self.open_shelf(False)
            assert item["title"]==TITLE and item["id"]==self.projects()[0].parent.name
            with p.expect_response("**"+SHELF+"/"+item["id"],timeout=120000) as preview:
                self.click(TITLE)
            view=preview.value.json()
            self.checkview(view,limit=1)
            self.checkpanel(RESTART)
            assert self.change(RESTART,"reopen")==dict(id=item["id"],preview=view["preview"])
            self.verify_ui()
        self.validate_order()
        self.r["stableAfterRestart"]=True
    def checkout(self):
        project,=self.projects()
        dest=self.home/"revision"
        result=self.cli("checkout","--data",project,"--goal",self.gid,"--home",self.home/"engineer","--destination",dest)
        assert result==dict(order=self.r["order"],round=1,original=CURRENT,previous=None,files=3)
        order_file=self.home/"engineer"/(result["order"]+".order")
        order=read(order_file)
        assert order["goal"]==self.gid and order["original"]==CURRENT and order["round"]==1 and order["previous"] is None
        assert order["sources"]==self.r["assets"] and order["reviewer"]==self.pub["reviewer"]
        assert order["engineer"]==self.pub["engineer"]
        assert set(order)=={"scope","goal","round","baseline","original","author","reviewer","sources","protocol","engineer","mandate","previous"}
        assert absent(order_file.read_bytes())
        self.r["confirmedAuthorAndReviewer"]=True
        assert tree(dest)==FILES and tree(self.source)==tree(project/"samples")==FILES
        self.r["checkout"]=dict(result,assets={path:sha(raw) for path,raw in tree(dest).items()},goal=order["goal"],reviewerChecked=True,otherMarkersFound=False)
        self.validate_order()

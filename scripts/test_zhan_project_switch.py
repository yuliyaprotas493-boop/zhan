"""Installed V9, no project paths on the owner's command line.

Use only disposable roles. The work and independent review operate separately on
copies and ordered assertions. The owner never signs or promotes an experience.
"""
import argparse
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import socket
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

from test_zhan_personal_intake import OLD, GOAL, FILES, assess, build, button, choose_from_page, shot
from test_zhan_personal_start import desktop
from test_zhan_project_kit import downloads, read_json, run, sha, wait_for

API="/api/stage-e/"
SHELF=API+"project-shelf"
NAME="订单状态与帮助"
RESTART="确认打开工程"
CREATE="授权并新建工程"
BACK="确认返回个人空间"


class LocalPage:
    """Watch the real network. No fulfilled responses, rehearsals or injected grants."""
    def __init__(self, page, link):
        self.page=page
        self.posts=[]
        self.allow=[]
        self.failures=[]
        self.reads=[]
        self.follow_reads=[]
        self.switch=False
        self.origin=urlsplit(link).netloc
        page.set_default_timeout(45000)
        page.route("**/*",self.guard)
        page.route_web_socket("**/*",lambda ws:(self.failures.append("WS"),ws.close()))
        page.on("pageerror",lambda e:self.failures.append(type(e).__name__))
        page.on("response",self.observe)
        with page.expect_response("**"+API+"launch") as launch:
            try:
                page.goto(link,wait_until="commit")
            except Exception:
                raise RuntimeError("应用首次连接失败") from None
        assert launch.value.ok and self.posts==["launch"]
        expect(button(page,"工程项目")).to_be_visible(timeout=45000)
        assert "#" not in page.url and not self.reads

    def observe(self, response):
        path=urlsplit(response.url).path
        if response.request.method=="POST" and path.startswith(API+"workspaces/"):
            print("下载请求",path.rsplit("/",1)[-1],response.status,flush=True)

    def guard(self,route):
        r=route.request
        url=urlsplit(r.url)
        path=url.path
        op=path.rsplit("/",1)[-1]
        progress=r.method=="GET" and path==SHELF+"/follow-ups" and url.query=="view=progress"
        if (url.scheme=="http" and re.fullmatch(r"127\.0\.0\.1:[1-9]\d{0,4}",url.netloc)
                and url.port and (not url.query or progress) and not url.fragment):
            if (self.switch and url.netloc!=self.origin and path=="/stage-e-genui.html"
                    and r.method=="GET" and r.is_navigation_request()):
                self.switch=False
                self.origin=url.netloc
                self.posts.clear()
            if url.netloc==self.origin:
                if r.method in ("GET","HEAD"):
                    # The personal space can update saved-idea progress (ZM-08).
                    # A project listing, preview or intake is still an explicit read.
                    if r.method=="GET" and path==SHELF+"/follow-ups":
                        self.follow_reads.append(r)
                    elif path.startswith((SHELF,API+"personal-intake")):
                        self.reads.append(path)
                    return route.continue_()
                if r.method=="POST" and path.startswith(API) and (
                        (path==API+"launch" and not self.posts) or
                        (op in self.allow and op not in self.posts and (
                            path==SHELF+"/"+op or path==API+"deliberations"
                            or re.fullmatch(API+r"deliberations/[^/]+/events",path)
                            or re.fullmatch(API+"personal-intake/[a-f0-9]{64}",path)
                            or re.fullmatch(API+"workspaces/g-[a-f0-9]{10}/(archive|trial-copy|proof)",path)))):
                    self.posts.append(op)
                    return route.continue_()
        self.failures.append((r.method,op[:16], "current" if url.netloc==self.origin else "other",
                              url.scheme, "switching" if self.switch else "settled",
                              bool(url.query),bool(url.fragment)))
        return route.abort()

    def change(self,label,op):
        previous=self.origin
        self.switch=True
        self.allow.append(op)
        started=monotonic()
        with self.page.expect_response("**"+API+"launch",timeout=180000) as launch:
            with self.page.expect_response("**"+SHELF+"/"+op,timeout=160000) as sent:
                button(self.page,label).click()
            assert sent.value.ok, (op,sent.value.status)
            # Chromium may release the previous response body as soon as the
            # real client navigates. Observe the actual destination exchange.
        assert launch.value.ok and self.posts==["launch"]
        assert self.origin==urlsplit(launch.value.url).netloc and self.origin!=previous and "#" not in self.page.url
        payload=launch.value.request.post_data_json
        assert set(payload)=={"code"} and re.fullmatch("[a-zA-Z0-9_-]{43}",payload["code"])
        # A service is retired before its successor's one-time link can be issued.
        with socket.socket() as conn:
            conn.settimeout(1)
            assert conn.connect_ex(("127.0.0.1",int(previous.split(":")[1])))!=0
        self.allow.clear()
        if op in ("return","continue"):
            expect(button(self.page,"工程项目")).to_be_visible()
        else:
            expect(self.page.get_by_text("任务",exact=True).first).to_be_visible()
        assert not self.failures
        print(op,round(1000*(monotonic()-started)),"ms，旧端口已关闭，新工作区已连接。",flush=True)
        return sent.value.request.post_data_json


@contextmanager
def session(app,home,browser,width,report,out,*,watcher=LocalPage):
    with desktop(app,home,report,cold=False,default_data=True) as link:
        page=browser.new_page(viewport=dict(width=width,height=844),has_touch=width<800,
                              is_mobile=width<800,service_workers="block",timezone_id="Asia/Shanghai")
        watch=None
        try:
            watch=watcher(page,link)
            yield watch
            assert not watch.failures,watch.failures
        except Exception:
            if watch and not page.is_closed() and "#" not in page.url:
                print("中断时的操作",watch.posts,"拦截",watch.failures,flush=True)
                page.screenshot(path=out/"interrupted.png")
            raise
        finally:
            page.close()
    assert report["exit"]==0


def selection(w,source,keys,out):
    p=w.page
    w.allow.extend(("deliberations","events","preview"))
    button(p,"说说我的想法").click()
    p.locator("textarea:visible").fill(OLD)
    button(p,"仅讨论").click()
    expect(p.locator(".discussion")).to_contain_text(OLD)
    button(p,"修改想法").click()
    p.locator(".wish-editor textarea:visible").fill(GOAL)
    button(p,"按新方向考虑").click()
    expect(p.locator(".discussion")).to_contain_text(GOAL)
    assert w.posts==["launch","deliberations","events"] and not w.reads
    # We have not registered a project or submitted work. The progress read
    # may only observe the empty set, never any note text or personal history.
    for request in w.follow_reads:
        response=request.response()
        assert response and response.ok and response.json()==dict(items=[],blocked=0)
    print("开项前仅查询已交办进度",len(w.follow_reads),"次，均为空。",flush=True)
    with p.expect_response("**"+SHELF):
        p.locator(".discussion").get_by_role("button",name="工程项目",exact=True).click()
    button(p,"新建工程").click()
    button(p,"取消").click()
    button(p,"返回").click()
    expect(p.locator(".discussion")).to_contain_text(GOAL)
    with p.expect_response("**"+SHELF) as listing:
        button(p,"工程项目").click()
    assert listing.value.json()==dict(items=[],blocked=0)
    button(p,"新建工程").click()
    p.get_by_label("项目名称",exact=True).fill(NAME)
    expect(p.get_by_label("工单上限",exact=True)).to_have_value("1")
    p.get_by_label("选择源码目录",exact=True).set_input_files(source)
    p.get_by_label("工程作者公开身份",exact=True).set_input_files(keys["engineer"])
    button(p,"核对授权范围").click()
    expect(p.get_by_role("alert").first).to_contain_text("请选择独审员提供的公开身份")
    expect(p.get_by_text("fixture-engineer · test-engineer", exact=True)).to_be_visible()
    assert w.posts==["launch","deliberations","events"]
    p.get_by_label("独审员公开身份",exact=True).set_input_files(keys["engineer"])
    button(p,"核对授权范围").click()
    expect(p.get_by_role("alert").first).to_contain_text("工程作者和独审员须使用不同")
    expect(p.get_by_label("项目名称",exact=True)).to_have_value(NAME)
    expect(p.get_by_label("工程作者公开身份",exact=True)).to_have_value(re.compile("public.json$"))
    assert w.posts==["launch","deliberations","events"]
    shot(p,out/"00-correction.png")
    p.get_by_label("独审员公开身份",exact=True).set_input_files(keys["reviewer"])
    with p.expect_response("**"+SHELF+"/preview") as checked:
        button(p,"核对授权范围").click()
    post=checked.value.request.post_data_json
    form=post["form"]
    assert set(post)=={"form"} and set(form)=={"files","title","orders","engineer","reviewer"}
    assert form["orders"]==1 and form["title"]==NAME
    assert all(form[role]==read_json(Path(path)) for role,path in keys.items())
    expected=[dict(path=k,size=len(v.encode()),sha256=sha(v.encode())) for k,v in FILES.items()]
    assert sorted(form["files"],key=lambda r:r["path"])==sorted(expected,key=lambda r:r["path"])
    assert w.posts==["launch","deliberations","events","preview"]
    assert not list((source.parent/".local/share/zhan").glob("zhan-projects-*"))
    view=checked.value.json()
    expect(button(p,CREATE)).to_be_visible()
    for f in FILES:
        expect(p.get_by_text(f,exact=True)).to_be_visible()
    for person in ("engineer","reviewer"):
        expect(p.get_by_text(form[person]["public_key"],exact=True)).to_be_visible()
    shot(p,out/"00-authorization.png")
    data=w.change(CREATE,"create")
    assert data["form"]==form and data["preview"]==view["preview"]
    assert len(data["contents"])==3 and all(base64.b64decode(encoded,validate=True)==FILES[f["path"]].encode()
                                              for f,encoded in zip(form["files"],data["contents"]))
    assert w.reads==[SHELF,SHELF,SHELF]
    return view


def resume(w,first,out):
    p=w.page
    with p.expect_response("**"+SHELF) as projects:
        button(p,"工程项目").click()
    assert projects.value.json()==dict(blocked=0,items=[dict(id=first["id"],title=NAME,sources=3,orders=1)])
    with p.expect_response("**"+SHELF+"/"+first["id"]) as remaining:
        button(p,NAME).click()
    view=remaining.value.json()
    assert view["remaining"]==0 and view["preview"]!=first["preview"]
    assert {**view,"remaining":1,"preview":first["preview"]}==first
    expect(p.get_by_text(re.compile("工单上限 1 张，剩余 0 张"))).to_be_visible()
    shot(p,out/"03-reopen.png")
    assert w.change(RESTART,"reopen")==dict(id=view["id"],preview=view["preview"])


def exercise(app,home,browser,out):
    revision=run(app,"check")["revision"]
    print(revision,"Chromium",browser.version,flush=True)
    source=home/"source"
    for name,text in FILES.items():
        path=source/name
        path.parent.mkdir(exist_ok=True,parents=True)
        path.write_text(text)
    keys={role:run(app,"identity","--role",role,"--member","fixture-"+role,"--family","test-"+role,
                   "--home",home/role)["public"] for role in ("engineer","reviewer")}
    sessions=[{},{}]
    shelf=home/".local/share/zhan"
    with session(app,home,browser,390,sessions[0],out) as w:
        first=selection(w,source,keys,out)
        project,=shelf.glob("zhan-projects-*/"+first["id"]+"/project")
        assert run(app,"orders","--data",project)["goals"]==[]
        assert not any(s.startswith(API+"personal-intake") for s in w.reads)
        gid=choose_from_page(w.page,w.posts,w.allow,out)
        stage=project/"work/goals"/gid
        wait_for(stage/"order-1.json",90)
        assert len(run(app,"orders","--data",project)["goals"])==1
        assignment=sha((stage/"order-1.json").read_bytes())
        print("个人原稿已修订，授权副本后仅一次交办，施工前退出。",flush=True)
    with session(app,home,browser,1280,sessions[1],out) as w:
        resume(w,first,out)
        assert assignment==sha((stage/"order-1.json").read_bytes())
        assert len(run(app,"orders","--data",project)["goals"])==1
        order=build(app,home,project,gid)
        wait_for(stage/"trial-1.json",90)
        trial,expected=assess(app,home,project,gid,source)
        print("独立测试身份已比对完整试用项目并签发五份测试回执。",flush=True)
        report=stage/"verification-report.json"
        wait_for(report,240)
        until=monotonic()+180
        while read_json(report)["verdict"]=="PENDING" and monotonic()<until:
            sleep(.2)
        state=read_json(report)
        assert state["verdict"]=="PASS" and all(state[k] is True for k in
                                  ("task_passed","integrity_passed","automaticDeliveryCheck"))
        w.allow.extend(("trial-copy","archive","proof"))
        w.page.reload()
        expect(w.page.get_by_text("任务",exact=True).first).to_be_visible()
        downloads(w.page,gid,home,trial_copy=True)
        assert w.posts==["launch","trial-copy","archive","proof"]
        shot(w.page,out/"04-delivery.png")
        button(w.page,"返回工作台").click()
        button(w.page,"菜单与对话").click()
        button(w.page,"返回个人空间").click()
        data=w.change(BACK,"return")
        assert set(data)=={"session"}
        expect(w.page.get_by_text(re.compile("把订单状态")).first).to_be_visible()
        assert w.posts==["launch"]
        shot(w.page,out/"05-personal.png")
    results=run(app,"verify","--packet",home/"proof.zip","--reviewer",keys["reviewer"])
    assert results["goal"]==gid and results["package"]==sha((home/"changes.zip").read_bytes()) and results["trial"]==trial
    restored=home/"restored"
    trial_check=run(app,"trial","--packet",home/"proof.zip","--reviewer",keys["reviewer"],
                    "--source",source,"--destination",restored)
    assert trial_check==dict(goal=gid,trial=trial,sourceCount=3,changedCount=2,
                              trialArchiveSha256=sha((home/"trial.zip").read_bytes()))
    with ZipFile(home/"trial.zip") as archive:
        assert set(archive.namelist())=={"project/"+s for s in FILES}
        for name,text in expected.items():
            assert archive.read("project/"+name)==(restored/name).read_bytes()==text.encode()
    assert not (stage/"acceptance.json").exists()
    assert all((source/name).read_text()==text for name,text in FILES.items())
    for f in project.rglob("*"):
        if f.is_file():
            raw=f.read_bytes()
            assert OLD.encode() not in raw and json.dumps(OLD)[1:-1].encode() not in raw
    summary=dict(revision=revision,chromium=browser.version,fixture=True,goal=gid,order=order,trial=trial,
                 offline=trial_check,sessions=sessions,receiptCount=5,ownerAccepted=False,
                 liveDispatch=False,issued=1,ordersRemaining=0,olderDraftFound=False,
                 downloads={k:sha((home/k).read_bytes()) for k in
                            ("proof.zip","changes.zip","forward.patch","reverse.patch","trial.zip")})
    (out/"result.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n")
    print("PASS 个人空间、开工程、选原话、停机、重开、交付、返回、离线验证。未代替本人签收。",flush=True)


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    opts=parser.parse_args()
    opts.output.mkdir()
    with TemporaryDirectory(prefix="switch-") as tmp,sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
        try:
            exercise(opts.app.resolve(),Path(tmp),browser,opts.output)
        finally:
            browser.close()

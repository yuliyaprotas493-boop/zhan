"""Test-only signed lifecycle via the released local UI on disposable data.

No existing home or existing project is accepted by this harness. Only the
learning test may operate its own acceptance button, after actually checking
the installation's signed feedback and comparing every downloaded byte.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright
from test_zhan_personal_intake import button, shot
from test_zhan_project_kit import run, read_json, sha, wait_for
from test_zhan_project_switch import LocalPage, CREATE, SHELF, API, session
from test_zhan_reuse_browser import change

TITLE="测试专用 · 退款说明"
ORIGINAL={"zh.json":'{"refund":"已返还","tip":"收款时间"}\n'.encode(),
          "使用说明.md":"# 订单详情\r\n状态为已返还，点开订单详情查看。\r\n".encode(),
          "en.txt":b"Refunded\n"}
RULES=[("已返还","已退款"),("已返还","已原路退回"),("订单详情","查看订单"),("收款时间","到账时间")]
ASK=[f"把“{a}”改成“{b}”" for a,b in RULES]


class TestPage(LocalPage):
    expected=None
    term=None
    def guard(self,route):
        request=route.request
        url=urlsplit(request.url)
        if (self.term and request.method=="POST" and url.path==API+"dialogue/search"
                and url.scheme=="http" and url.netloc==self.origin and not url.query and not url.fragment
                and request.post_data_json=={"query":self.term}):
            self.term=None
            self.posts.append("search")
            return route.continue_()
        if request.method=="POST" and self.expected and url.path==self.expected and (
                url.scheme=="http" and url.netloc==self.origin and not url.query and not url.fragment):
            self.expected=None
            self.posts.append(url.path.rsplit("/",1)[1])
            return route.continue_()
        return super().guard(route)

    def send(self,path,label):
        assert self.expected is None
        self.expected=API+path
        with self.page.expect_response(lambda r:r.request.method=="POST" and
                urlsplit(r.url).path==API+path,timeout=120000) as result:
            button(self.page,label).click(timeout=60000)
        assert not self.expected
        return result.value

    def reopen(self):
        self.page.reload(wait_until="commit")
        expect(self.page.get_by_text("任务",exact=True).first).to_be_visible(timeout=90000)

    def shortcut(self,term,label):
        assert self.expected is self.term is None
        button(self.page,"菜单与对话").click()
        drawer=self.page.locator("aside.drawer")
        self.term=term
        with self.page.expect_response(lambda r:r.request.method=="POST" and
                urlsplit(r.url).path==API+"dialogue/search",timeout=45000) as result:
            drawer.get_by_role("searchbox",name="搜索工作台").fill(term)
        assert self.term is None and result.value.ok and result.value.json()["actionAllowed"] is False
        drawer.locator("button[data-result]").filter(has=self.page.get_by_text(label,exact=True)).click()

    def detail(self,gid):
        self.reopen()
        self.page.locator(f'[data-card-id="live-ws-{gid}"]').first.dblclick(timeout=60000)
        expect(self.page.get_by_role("dialog")).to_be_visible(timeout=60000)

    def issue(self,text,*,reject=False,prepared=False):
        p=self.page
        if prepared:
            # No test-side refill: prove this is exactly what came from chat.
            expect(p.locator(".wish-form textarea")).to_have_value(text)
        else:
            if not p.locator("textarea:visible").count():
                button(p,"记一件事").click()
            p.locator("textarea:visible").fill(text)
        response=self.send("goals","交给绽")
        body=response.json()
        assert response.request.post_data_json["text"]==text
        if reject:
            assert response.status==409 and body.get("textScope") is True
            expect(p.get_by_text(re.compile("未占用工单")).first).to_be_visible(timeout=30000)
            assert p.locator("textarea:visible").input_value()==text
            return
        assert response.ok and re.fullmatch("g-[a-f0-9]{10}",body["id"]),response.status
        expect(p.locator("textarea:visible")).to_have_count(0,timeout=60000)
        return body["id"]


def new(project,w,limit):
    p=w.page
    w.allow.extend(("programs","preview"))
    button(p,"工程项目").click()
    button(p,"新建工程").click()
    button(p,"本机文字修订").click()
    p.get_by_label("项目名称",exact=True).fill(TITLE)
    p.get_by_label("工单上限",exact=True).fill(str(limit))
    p.get_by_label("选择文本目录",exact=True).set_input_files(project)
    with p.expect_response("**"+SHELF+"/preview",timeout=120000) as review:
        button(p,"核对授权范围").click()
    view=review.value.json()
    assert view["title"]==TITLE and view["orders"]==view["remaining"]==limit
    assert view["reviewer"]["member"]=="local-text-auditor" and view["engineer"]["member"]=="local-text-editor"
    assert {item["path"]:item["sha256"] for item in view["files"]}=={k:sha(v) for k,v in ORIGINAL.items()}
    assert w.change(CREATE,"create")["preview"]==view["preview"]
    return view


def final(data,gid):
    stage=data/"work/goals"/gid
    report=stage/"verification-report.json"
    wait_for(report,300)
    until=monotonic()+150
    result=read_json(report)
    while result["verdict"]=="PENDING" and monotonic()<until:
        sleep(.25)
        result=read_json(report)
    assert result["verdict"]=="PASS" and all(result[k] is True for k in
                    ("integrity_passed","task_passed","automaticDeliveryCheck"))
    assert not (stage/"acceptance.json").exists()
    return read_json(stage/"meta.json")["capsule"]["integrity"]


def take(w,gid,kind,label,dest):
    with w.page.expect_download(timeout=120000) as dl:
        response=w.send(f"workspaces/{gid}/{kind}",label)
    assert response.ok
    dl.value.save_as(dest)


def verify(app,w,gid,data,base,reviewer,index):
    capsule=final(data,gid)
    w.detail(gid)
    p=w.page
    dialog=p.get_by_role("dialog")
    # Opening the sheet and receiving the verified goal are separate events.
    expect(button(p,"签收本次交付")).to_be_visible(timeout=60000)
    expect(dialog.get_by_role("button",name="下载完整试用副本",exact=True)).to_have_count(1)
    expect(dialog).not_to_contain_text("外部费用未知")
    kit=base/gid
    kit.mkdir()
    take(w,gid,"trial-copy","下载完整试用副本",kit/"trial.zip")
    with ZipFile(kit/"trial.zip") as archive:
        assert set(archive.namelist())=={"project/"+name for name in ORIGINAL}
        left,right=RULES[index]
        for name,before in ORIGINAL.items():
            assert archive.read("project/"+name)==before.replace(left.encode(),right.encode())
    p.get_by_text("查看独审依据",exact=True).first.click()
    take(w,gid,"proof","下载独审核对包",kit/"proof.zip")
    proof=run(app,"verify","--packet",kit/"proof.zip","--reviewer",reviewer)
    assert proof["goal"]==gid
    with ZipFile(kit/"proof.zip") as archive:
        trial=json.loads(archive.read("trial.json"))
        signed=json.loads(archive.read("evidence.json"))
        assert "modelReview" not in signed and "逐字" in signed["reason"]
        assert (trial["submission"].get("afterReturn") or {"reason":trial["original"]})["reason"]==ASK[index]
        assert trial["sources"]=={k:sha(v) for k,v in ORIGINAL.items()}
    print("临时测试账户，实际文件与独审记录一致",index,flush=True)
    return capsule,trial


def ledger(data):
    with closing(sqlite3.connect((data/"work/goals/.requests.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
        return {t:db.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in
                ("development_orders","development_returns","development_reuse")}


def desk_option(p,name):
    button(p,"菜单与对话").click()
    drawer=p.locator("aside.drawer")
    button(drawer,name).click()


def from_chat(w,data,out):
    p=w.page
    p.locator(".wish-form textarea").fill("")
    button(p,"取消").click()
    desk_option(p,"打开对话 · 创作 · 脉络")
    p.get_by_role("textbox",name="对话草稿").fill(ASK[0])
    shot(p,out/"from-chat.png")
    button(p,"带到工作台").click()
    expect(p.locator(".wish-form textarea")).to_have_value(ASK[0])
    assert not ledger(data)["development_orders"]
    shot(p,out/"before-order.png")


def project_crew(w,gid,out):
    p=w.page
    w.reopen()
    nav=p.locator(".task-navigator")
    row=nav.locator(f'[data-card-id="live-ws-{gid}"]')
    expect(row).to_be_visible(timeout=60000)
    button(nav,"队列").click()
    expect(row).to_be_visible()
    shot(p,out/"queue.png")
    button(nav,"谁等谁").click()
    if row.locator(".tn-line").get_attribute("aria-expanded")!="true":
        row.locator(".tn-line").click()
    expect(row.locator(".tn-steps")).to_be_visible(timeout=60000)
    steps=row.locator(".tn-step")
    if steps.count():
        steps.first.click()
        expect(row.locator(".tn-related")).to_be_visible()
    shot(p,out/"dependencies.png")
    button(nav,"清单").click()
    w.shortcut("队列四类","任务队列")
    expect(button(nav,"队列")).to_have_attribute("aria-pressed","true")
    w.shortcut("任务树","谁等谁")
    expect(button(nav,"谁等谁")).to_have_attribute("aria-pressed","true")
    expect(row.locator(".tn-steps")).to_be_visible(timeout=30000)
    shot(p,out/"tree-shortcut.png")
    button(nav,"清单").click()
    desk_option(p,"蜂群")
    crew=p.locator(".org-home .project-crews")
    crew.locator(".crew-title").first.click()
    crew=p.get_by_role("region",name="工程分工")
    expect(crew.locator(".crew-stages li[data-done=true]")).to_have_count(5,timeout=30000)
    expect(p.get_by_role("textbox",name="对话草稿")).not_to_be_visible()
    expect(crew.locator(".crew-body")).to_contain_text("独立程序复核",timeout=45000)
    roles=crew.get_by_text("交办时的席位分工",exact=True)
    if roles.count():
        roles.first.click()
    shot(p,out/"work-crew.png")
    button(crew,"查看工单现场").click()
    expect(button(p,"讨论本单")).to_be_visible(timeout=30000)


def covered_transcript(w,room,out):
    """A late, real response must not download plaintext behind the crew pane."""
    p=w.page
    button(p,"脉络").click()
    summary=p.locator("summary").filter(has_text="保存本话题记录")
    summary.click(timeout=30000)
    downloads=[]
    def watch(download):
        downloads.append(download)
    endpoint="http://"+w.origin+API+"dialogue/view/"+room
    intercepted=[]
    def cover(route):
        assert route.request.method=="GET"
        p.locator(".org-home .crew-title").first.click()
        crew=p.get_by_role("region",name="工程分工")
        expect(crew).to_be_visible(timeout=30000)
        expect(summary).not_to_be_visible()
        intercepted.append(True)
        route.fallback()
    p.on("download",watch)
    p.route(endpoint,cover,times=1)
    try:
        with p.expect_response(lambda r:r.url==endpoint,timeout=60000) as response:
            button(p,"下载文本").click()
        assert response.value.ok and intercepted
        crew=p.get_by_role("region",name="工程分工")
        shot(p,out/"covered-transcript.png")
        button(crew,"回到对话").click()
        expect(summary).to_be_visible()
        p.wait_for_timeout(550)
        assert not downloads
        expect(p.locator(".room-archive")).not_to_contain_text("已请求下载")
        button(p,"对话").click()
        print("工程分工遮住对话时已取消明文下载。",flush=True)
    finally:
        p.remove_listener("download",watch)
        p.unroute(endpoint,cover)


def discussion(w,gid,out):
    """Use a goal-scoped notebook. No authorisation to spend a second order here."""
    p=w.page
    project_crew(w,gid,out)
    expect(button(p,"讨论本单")).to_be_visible(timeout=30000)
    shot(p,out/"work.png")
    r=w.send("dialogue/work","讨论本单")
    assert r.ok and r.request.post_data_json["goal"]==gid
    payload=r.json()
    room=next(item for item in payload["rooms"] if item["id"]==payload["room"])
    assert room["goal"]==gid and not payload["turns"]
    button(p,"引用原话").click()
    expect(button(p,"移除引用")).to_contain_text(ASK[0])
    button(p,"移除引用").click()
    p.get_by_role("textbox",name="对话草稿").fill(ASK[1])
    response=w.send("dialogue","存为本机笔记")
    assert response.ok and response.request.post_data_json["room"]==room["id"]
    expect(p.get_by_role("log",name="消息记录")).to_contain_text(ASK[1],timeout=30000)
    shot(p,out/"discuss.png")
    covered_transcript(w,room["id"],out)
    # Both exits should return to the same conversation when a wide screen narrows.
    for exit_type in ("escape","collapse"):
        title=p.locator(".org-home .crew-title").first
        title.click()
        crew=p.get_by_role("region",name="工程分工")
        expect(crew).to_be_visible(timeout=30000)
        if exit_type=="escape":
            p.keyboard.press("Escape")
        else:
            title.click()
        expect(crew).not_to_be_visible()
        old=p.viewport_size
        p.set_viewport_size({"width":390,"height":844})
        expect(button(p,"回到工单")).to_be_visible()
        expect(p.get_by_role("log",name="消息记录")).to_contain_text(ASK[1],timeout=30000)
        p.set_viewport_size(old)
    print("Esc 和收起分工后切至窄屏仍显示本单讨论。",flush=True)
    size=p.viewport_size
    p.set_viewport_size({"width":390,"height":844})
    expect(button(p,"回到工单")).to_be_visible()
    shot(p,out/"discuss-390.png")
    button(p,"回到工单").click()
    expect(button(p,"退回修改")).to_be_visible(timeout=30000)
    shot(p,out/"work-390.png")
    p.set_viewport_size(size)


def rework(w,data,gid,cap,verify_next,out,*,discuss=False):
    p=w.page
    if discuss:
        discussion(w,gid,out)
        assert ledger(data)==dict(development_orders=1,development_returns=0,development_reuse=0)
    button(p,"退回修改").click()
    box=p.locator("textarea:visible")
    for reason in ("改成更准确的表达。",ASK[0],ASK[1]):
        if discuss and reason==ASK[1]:
            box.fill("")
            button(p,"引用本单最近笔记").click()
            assert box.input_value()==ASK[1]
            shot(p,out/"quote-note.png")
        else:
            box.fill(reason)
        r=w.send(f"workspaces/{gid}/return","退回并安排修改")
        assert r.request.post_data_json==dict(action="revise",reason=reason,capsuleSha256=cap)
        if reason!=ASK[1]:
            assert r.status==409 and r.json().get("textScope") is True
            expect(p.get_by_text(re.compile("未安排修改")).first).to_be_visible(timeout=60000)
            assert ledger(data)==dict(development_orders=1,development_returns=0,development_reuse=0)
            assert box.input_value()==reason
        else:
            assert r.ok
            second=r.json()["projectDelivery"]["ownerReturn"]["nextGoal"]
    assert second!=gid and ledger(data)==dict(development_orders=2,development_returns=1,development_reuse=0)
    _,trial=verify_next(second,1)
    assert trial["original"]==ASK[0] and trial["submission"]["afterReturn"]["goal"]==gid
    shot(p,out/"revised.png")
    if discuss:
        r=w.send("dialogue/work","讨论本单")
        payload=r.json()
        assert r.ok and not payload["turns"]
        assert any(t["id"]==payload["room"] and t["goal"]==second for t in payload["rooms"])
        expect(p.get_by_role("textbox",name="对话草稿")).to_have_value("")
    w.reopen()
    for index,expected in ((0,gid),(1,second)):
        actual=w.issue(ASK[index])
        assert actual==expected,(index,actual,expected)
    assert ledger(data)==dict(development_orders=2,development_returns=1,development_reuse=0)
    assert not list((data/"work/goals").glob("g-*/acceptance.json"))
    print("原话和修改要求各自复用原单，保留两份回件，不重复计数。",flush=True)
    return [gid,second]


def learning(w,data,gid,cap,verify_next,out,*,home):
    assert home.is_absolute() and home.resolve().parent==Path("/tmp")
    assert home.name.startswith("zhan-disposable-owner-") and not home.is_symlink()
    assert data.resolve().is_relative_to(home/".local/share/zhan") and data.name=="project"
    marker,=data.parent.glob("started-*.json")
    assert read_json(marker)["title"]==TITLE
    assert {p.name:p.read_bytes() for p in (home/"source").iterdir()}==ORIGINAL
    p=w.page
    accepted=[]
    def approve_test_only(d):
        if not accepted and d.type=="confirm" and d.message=="确认已查看并签收当前版本？获准的经验会作为候选保留。":
            accepted.append(True)
            return d.accept()
        w.failures.append("unexpected dialog")
        d.dismiss()
    p.on("dialog",approve_test_only)
    def act(label,operation,status,revision=None):
        w.expected=API+f"workspaces/{gid}/"+("accept" if operation=="accept" else "learning")
        return change(p,gid,cap,label,operation,status,revision)
    rev=act("签收本次交付","accept","available")
    assert accepted==[True] and not list((data/"work/private/reuse-requests").glob("*.json"))
    record=data/"work/goals"/gid/"acceptance.json"
    saved=record.read_bytes()
    section=p.get_by_role("region",name="签收后的经验")
    expect(section).to_contain_text("还没有允许复用。",timeout=60000)
    waiting=act("允许复用并送独审","allow","waiting",rev)
    expect(section).to_contain_text("已通过独立审查，允许复用。",timeout=240000)
    assert len(list((data/"work/private/reuse-requests").glob("*.sig")))==1
    section.scroll_into_view_if_needed()
    expect(section).to_be_in_viewport()
    p.wait_for_timeout(350)
    shot(p,out/"reuse.png")
    print("测试账户签收后另行授权，独立程序已复核同改文件。",flush=True)
    w.reopen()
    second=w.issue(ASK[2])
    _,next_trial=verify_next(second,2)
    assert "获准的 1 组" in next_trial["understanding"] and "1 份没有匹配" in next_trial["understanding"]
    assert ASK[0] not in json.dumps(next_trial,ensure_ascii=False)
    shot(p,out/"use.png")
    w.detail(gid)
    act("停止复用","stop","disabled",waiting)
    expect(section).to_contain_text("已停止复用",timeout=60000)
    section.scroll_into_view_if_needed()
    expect(section).to_be_in_viewport()
    p.wait_for_timeout(350)
    shot(p,out/"stopped.png")
    w.reopen()
    third=w.issue(ASK[3])
    _,last=verify_next(third,3)
    assert "获准的" not in last["understanding"]
    assert len({gid,second,third})==3
    assert saved==record.read_bytes() and list((data/"work/goals").glob("g-*/acceptance.json"))==[record]
    assert ledger(data)==dict(development_orders=3,development_returns=0,development_reuse=2)
    print("第二单只比对获准的关联文件，停止后第三单没有沿用。",flush=True)
    return [gid,second,third]


def exercise(app,home,browser,out,case):
    assert home.name.startswith("zhan-disposable-owner-") and home.resolve().parent==Path("/tmp")
    assert not home.is_symlink() and not list(home.iterdir()) and case in ("rework","learning","conversation")
    source=home/"source"
    source.mkdir()
    initial=run(app,"check")
    for name,value in ORIGINAL.items():
        (source/name).write_bytes(value)
    desk={}
    with session(app,home,browser,1280,desk,out,watcher=TestPage) as w:
        w.page.set_default_timeout(60000)
        config=new(source,w,3 if case=="learning" else 2)
        data,=(home/".local/share/zhan").glob("zhan-projects-*/"+config["id"]+"/project")
        assert data.is_relative_to(home) and not list((data/"work/goals").glob("g-*"))
        reviewer=home/"reviewer.json"
        reviewer.write_text(json.dumps(config["reviewer"]))
        for invalid in ("改一下所有退款文案","把“找不到的内容”改成“新词”","把“refund”改成“status”"):
            w.issue(invalid,reject=True)
            assert not ledger(data)["development_orders"]
        shot(w.page,out/"refused.png")
        if case=="conversation":
            from_chat(w,data,out)
        gid=w.issue(ASK[0],prepared=case=="conversation")
        def checked(goal,index):
            return verify(app,w,goal,data,home,reviewer,index)
        cap,_=checked(gid,0)
        if case in ("rework","conversation"):
            ids=rework(w,data,gid,cap,checked,out,discuss=case=="conversation")
        else:
            ids=learning(w,data,gid,cap,checked,out,home=home)
        assert not w.failures and w.expected is None
        assert {p.name:p.read_bytes() for p in source.iterdir()}==ORIGINAL
        counts=ledger(data)
    assert desk["exit"]==0
    result=dict(revision=initial["revision"],case=case,fixture=True,liveDispatch=False,
                chromium=browser.version,orders=ids,counts=counts,signatureByTestOwner=case=="learning",
                realUserAccepted=False,originalsPreserved=True,session=desk)
    (out/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app",type=Path,required=True)
    parser.add_argument("--case",choices=("rework","learning","conversation"),required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    args.output.mkdir()
    with TemporaryDirectory(prefix="zhan-disposable-owner-",dir="/tmp") as tmp,sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
        try:
            exercise(args.app.resolve(),Path(tmp),browser,args.output,args.case)
        finally:
            browser.close()

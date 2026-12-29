"""Installed kit, Chromium, isolated author/reviewer fixture and offline delivery. No owner acceptance."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import sync_playwright, expect

from test_zhan_personal_start import desktop
from test_zhan_project_kit import connected, downloads, read_json, run, serve, sha, wait_for

OLD="周四讨论过的私人草稿，原计划改订单页的排序。"
GOAL="把订单状态里“已返还”改成“已退款”。\n中英文状态编号和金额示例保持不变，帮助里也用新说法。"
FILES={"i18n/zh-CN.json":'{"paid":"已支付","refunded":"已返还"}\n',
       "help.md":"## 订单状态\n\n已支付、已返还。示例金额为 6.50。\n",
       "i18n/en.json":'{"paid":"Paid","refunded":"Refunded"}\n'}


def button(page,label):
    return page.get_by_role("button",name=label,exact=True).first


def shot(page,target):
    assert not page.url.split("#")[1:] and page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=target)


@contextmanager
def note_page(browser,link):
    # The personal launcher has no project or Tasks tab.
    base=urlsplit(link)
    assert base.hostname=="127.0.0.1" and base.scheme=="http"
    tab=browser.new_page(viewport={"width":390,"height":844},has_touch=True,is_mobile=True,service_workers="block")
    posts,blocked=[],[]
    def guard(route):
        r=route.request
        url=urlsplit(r.url)
        op=url.path.split("/")[-1]
        if url.netloc==base.netloc and url.scheme==base.scheme and not url.query:
            if r.method in ("GET","HEAD"):
                return route.continue_()
            if r.method=="POST" and [op]==["launch","deliberations","events"][len(posts):][:1]:
                posts.append(op)
                return route.continue_()
        blocked.append(r.method)
        return route.abort()
    tab.route("**/*",guard)
    tab.route_web_socket("**/*",lambda ws:(blocked.append("WS"),ws.close()))
    try:
        with tab.expect_response("**/api/stage-e/launch") as sent:
            try:
                tab.goto(link,wait_until="commit")
            except Exception:
                raise RuntimeError("个人空间一次性连接失败") from None
        assert sent.value.ok
        expect(button(tab,"说说我的想法")).to_be_visible(timeout=45000)
        assert "#" not in tab.url
        yield tab,posts
        assert not blocked
    finally:
        tab.close()


def record(app,home,browser):
    report={}
    with desktop(app,home,report,cold=False) as link:
        with note_page(browser,link) as (page,posts):
            button(page,"说说我的想法").click()
            page.locator("textarea:visible").fill(OLD)
            button(page,"仅讨论").click()
            expect(page.locator(".discussion")).to_contain_text(OLD,timeout=40000)
            button(page,"修改想法").click()
            page.locator(".wish-editor textarea:visible").fill(GOAL)
            button(page,"按新方向考虑").click()
            expect(page.locator(".discussion")).to_contain_text(GOAL,timeout=40000)
            assert posts==["launch","deliberations","events"]
    assert report["exit"]==0
    return home/"data/zhan/personal"


def choose(browser,link,dest):
    allow=[]
    with connected(browser,link,390,allow=allow) as (page,posts):
        return choose_from_page(page,posts,allow,dest)


def choose_from_page(page,posts,allow,dest):
    page.set_default_timeout(40000)
    picker=button(page,"从个人空间选择")
    with page.expect_response("**/api/stage-e/personal-intake") as read:
        picker.click()
    entry,=read.value.json()["items"]
    assert entry["revised"] is True and entry["title"]==GOAL
    ref=entry["ref"]
    assert re.fullmatch("[a-f0-9]{64}",ref)
    path="**/api/stage-e/personal-intake/"+ref
    dialog=page.get_by_role("dialog",name="从个人空间选择")
    with page.expect_response(path) as preview:
        dialog.get_by_role("button",name=re.compile("把订单状态")).click()
    body=preview.value.json()
    assert body["text"]==GOAL and body["paths"]==sorted(FILES)
    assert body["remaining"]==1 and "goalId" not in body
    expect(dialog.locator(".intake-text")).to_have_text(GOAL)
    expect(dialog).to_contain_text("fixture-engineer")
    expect(dialog).to_contain_text("fixture-reviewer")
    expect(dialog).to_contain_text("剩余 1 张")
    dialog.get_by_text("查看授权文件",exact=True).click()
    for name in FILES:
        expect(dialog.get_by_text(name,exact=True)).to_be_visible()
    assert OLD not in dialog.inner_text() and posts==["launch"]
    shot(page,dest/"01-preview.png")
    allow.append(ref)
    with page.expect_response(path,timeout=90000) as posted:
        button(page,"交办这句话").click()
    assert posted.value.ok and posted.value.request.post_data_json==dict(preview=body["preview"])
    gid=posted.value.json()["id"]
    assert re.fullmatch("g-[0-9a-f]{10}",gid)
    expect(dialog).to_have_count(0,timeout=90000)
    expect(page.get_by_text("分工与施工记录",exact=True).first).to_be_visible(timeout=90000)
    assert posts==["launch",ref]
    shot(page,dest/"02-progress.png")
    return gid


def build(app,home,d,gid):
    engineer=["--data",d,"--goal",gid,"--home",home/"engineer"]
    revision=home/"amended"
    order=run(app,"checkout",*engineer,"--destination",revision)
    assert order["original"]==GOAL and order["round"]==1 and order["previous"] is None
    assert OLD not in json.dumps(order,ensure_ascii=False)
    for name in ("i18n/zh-CN.json","help.md"):
        file=revision/name
        file.write_text(file.read_text().replace("已返还","已退款"))
    run(app,"submit",*engineer,"--order",order["order"],"--revision",revision,"--summary","统一退款文案",
        "--why","订单页与帮助需要相同说法","--accept","核对中英文状态、编号和金额")
    return order["order"]


def assess(app,home,d,gid,source):
    reviewer=["--data",d,"--goal",gid,"--home",home/"reviewer"]
    dest=home/"independent"
    trial=run(app,"inspect",*reviewer,"--originals",source,"--destination",dest)
    assert trial["original"]==GOAL and trial["round"]==1
    assert OLD not in json.dumps(trial,ensure_ascii=False)
    actual={p.relative_to(dest).as_posix():p.read_text() for p in dest.rglob("*") if p.is_file()}
    expected={"i18n/zh-CN.json":'{"paid":"已支付","refunded":"已退款"}\n',
              "help.md":"## 订单状态\n\n已支付、已退款。示例金额为 6.50。\n","i18n/en.json":FILES["i18n/en.json"]}
    assert actual==expected and set(read_json(dest/"i18n/zh-CN.json"))==set(read_json(dest/"i18n/en.json"))
    log=home/"checks.json"
    log.write_text(json.dumps(dict(expected=expected,actual=actual),ensure_ascii=False))
    decision=run(app,"decide",*reviewer,"--trial",trial["trial"],"--tested",dest,"--method","逐字核对三份订单文件和中英文编号",
                 "--log",log,"--decision","pass","--reason","退款文案统一，编号、英文和金额示例不变")
    assert decision["ownerAccepted"] is False and decision["receiptsSigned"]==5
    return trial["trial"],expected


def exercise(app,home,browser,out):
    revision=run(app,"check")["revision"]
    print(revision,"Chromium",browser.version,flush=True)
    profile=record(app,home,browser)
    print("个人空间记录原稿并改写，未派工。",flush=True)
    source=home/"source"
    for name,body in FILES.items():
        path=source/name
        path.parent.mkdir(exist_ok=True,parents=True)
        path.write_text(body)
    keys={role:run(app,"identity","--role",role,"--member","fixture-"+role,"--family","test-"+role,
                        "--home",home/role)["public"] for role in ("engineer","reviewer")}
    project=home/"orders"
    with serve(app,project,"--source",source,"--engineer",keys["engineer"],"--reviewer",keys["reviewer"],
               "--orders","1","--from-personal",profile,timeout=120) as link:
        gid=choose(browser,link,out)
        stage=project/"work/goals"/gid
        wait_for(stage/"order-1.json",90)
        assert len(run(app,"orders","--data",project)["goals"])==1
        print("已核对三份文件及两方身份，手机宽度一次提交。",flush=True)
    with serve(app,project,timeout=120):
        order=build(app,home,project,gid)
        wait_for(stage/"trial-1.json",90)
        trial,expected=assess(app,home,project,gid,source)
        print("隔离测试身份分别处理施工与试用，通过后核验两份修改和清单。",flush=True)
        report=stage/"verification-report.json"
        wait_for(report,240)
        until=monotonic()+180
        while read_json(report)["verdict"]=="PENDING" and monotonic()<until:
            sleep(.2)
        state=read_json(report)
        assert state["verdict"]=="PASS"
        assert all(state.get(k) is True for k in ("task_passed","integrity_passed","automaticDeliveryCheck"))
    with serve(app,project,timeout=120) as link:
        with connected(browser,link,1280,allow=["trial-copy","archive","proof"]) as (page,posts):
            expect(button(page,"从个人空间选择")).to_have_count(0)
            downloads(page,gid,home,trial_copy=True)
            shot(page,out/"03-delivery.png")
            assert posts==["launch","trial-copy","archive","proof"]
    result=run(app,"verify","--packet",home/"proof.zip","--reviewer",keys["reviewer"])
    assert result["package"]==sha((home/"changes.zip").read_bytes()) and result["trial"]==trial and result["goal"]==gid
    restored=home/"restored"
    offline=run(app,"trial","--packet",home/"proof.zip","--reviewer",keys["reviewer"],
                "--source",source,"--destination",restored)
    assert offline==dict(goal=gid,trial=trial,sourceCount=3,changedCount=2,
                         trialArchiveSha256=sha((home/"trial.zip").read_bytes()))
    with ZipFile(home/"trial.zip") as z:
        assert set(z.namelist())=={"project/"+s for s in expected}
        for name,text in expected.items():
            assert z.read("project/"+name)==(restored/name).read_bytes()==text.encode()
    assert not (stage/"acceptance.json").exists()
    assert all((source/name).read_text()==text for name,text in FILES.items())
    for f in project.rglob("*"):
        if f.is_file():
            raw=f.read_bytes()
            assert OLD.encode() not in raw and json.dumps(OLD)[1:-1].encode() not in raw
    summary=dict(revision=revision,chromium=browser.version,fixture=True,goal=gid,order=order,trial=trial,
                 offline=offline,receipts=5,ownerAccepted=False,previousDraftFound=False)
    (out/"result.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n")
    print("PASS 脱开个人空间后重开，桌面下载五份材料并离线还原。原件不变，未代签收。",flush=True)


if __name__=="__main__":
    os.umask(0o077)
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--app",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    opts=cli.parse_args()
    opts.output.mkdir()
    with TemporaryDirectory(prefix="intake-") as tmp,sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
        try:
            exercise(opts.app.resolve(),Path(tmp),browser,opts.output)
        finally:
            browser.close()

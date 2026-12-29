"""Isolated installation test. Identities and verdicts here are disposable test fixtures only."""
from contextlib import contextmanager
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import pty
import re
import select
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import sync_playwright,expect

GOAL = "给名册的操作说明和帮助页都加上按姓名查找的说明。"
NEXT = "输入姓名可查找，清空输入后恢复名单。\n"


def read_json(path):
    return json.loads(path.read_bytes())


def sha(raw):
    return sha256(raw).hexdigest()


def wait_for(path,seconds=45):
    until=time.monotonic()+seconds
    while time.monotonic()<until and not path.exists():
        time.sleep(.15)
    assert path.exists(),path.name


def run(app,action,*args):
    result=subprocess.run([sys.executable,"-IB",app,action,*map(str,args)],capture_output=True,timeout=270)
    if result.returncode:
        raise RuntimeError(action,result.stderr.decode()[-350:],result.stdout.decode()[-140:])
    if action in ("settle","decide"):
        return json.loads(result.stdout[result.stdout.index(b"{"):])
    return json.loads(result.stdout)


@contextmanager
def serve(app,root,*extra,timeout=30,progress=None):
    """Exercise the one-use local link. Do not log it, even on a failed check."""
    master,slave=pty.openpty()
    proc=subprocess.Popen([sys.executable,"-IB",app,"start","--data",root,"--port","0","--link",*map(str,extra)],
                          stdout=slave,stderr=subprocess.PIPE)
    os.close(slave)
    early=None
    try:
        output=b""
        deadline=time.monotonic()+timeout
        while b"#launch=" not in output or not output.endswith(b"\n"):
            streams=[master,proc.stderr] if progress and early is None else [master]
            wait=max(0,deadline-time.monotonic()) if progress else timeout
            ready=select.select(streams,[],[],wait)[0]
            if not ready:
                if progress:
                    progress("启动超时",proc.pid)
                raise TimeoutError("server startup timed out")
            if proc.stderr in ready:
                early=os.read(proc.stderr.fileno(),4096)
                if "本机项目已限定".encode() in early:
                    progress("开项设置已读",proc.pid)
                if master not in ready:
                    continue
            first=not output
            try:
                output+=os.read(master,4096)
            except OSError as error:
                if proc.wait(timeout=3):
                    raise RuntimeError(((early or b"")+proc.stderr.read()).decode()[-680:]) from None
                raise error
            if first and progress and (b"owner JSON" in output or "本机服务已就绪".encode() in output):
                progress("服务地址就绪",proc.pid)
        link,=re.findall(rb"http://127[.]0[.]0[.]1:[0-9]+/stage-e-genui.html#launch=[A-Za-z0-9_-]{43}",output)
        assert read_json(root/"work/.owner").encode() not in output
        assert read_json(root/"work/authority.json")["rehearsal"] is False
        if progress:
            progress("一次性连接就绪",proc.pid)
        yield link.decode()
    finally:
        os.close(master)
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
        try:
            _,stderr=proc.communicate(timeout=35)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        stderr=(early or b"")+stderr
        assert b"#launch=" not in stderr
        if stderr and b"Traceback" in stderr:
            print(stderr.decode()[-800:],file=sys.stderr)
        if sys.exc_info()[0] is None:
            assert proc.returncode==0


@contextmanager
def connected(browser,link,width,*,allow=()):
    base=urlsplit(link)
    assert base.hostname=="127.0.0.1" and base.scheme=="http"
    page=browser.new_page(viewport={"width":width,"height":844},is_mobile=width<800,
                          has_touch=width<800,timezone_id="Asia/Shanghai",color_scheme="light")
    page.set_default_timeout(16000)
    blocked=[]
    mutations=[]
    def guard(route):
        request=route.request
        url=urlsplit(request.url)
        op=url.path.rsplit("/",1)[-1]
        if (url.netloc==base.netloc and url.scheme==base.scheme and "token=" not in request.url
                and "#launch=" not in request.url):
            if request.method in ("GET","HEAD"):
                return route.continue_()
            if request.method=="POST" and op in ("launch",*allow) and op not in mutations:
                mutations.append(op)
                return route.continue_()
        blocked.append(request.method)
        return route.abort()
    page.route("**/*",guard)
    page.on("dialog",lambda d:d.dismiss())
    try:
        with page.expect_response(lambda r:r.url.endswith("/api/stage-e/launch")) as ticket:
            try:
                page.goto(link)
            except Exception:
                raise RuntimeError("one-use connection failed") from None
        assert ticket.value.ok
        expect(page.get_by_text("任务",exact=True).first).to_be_visible(timeout=18000)
        assert "#" not in page.url
        yield page,mutations
        assert not blocked,blocked
    finally:
        page.close()


def submit(page,text):
    page.get_by_role("button",name="说说我的想法",exact=True).click()
    box=page.locator("textarea:visible")
    box.fill(text)
    assert box.input_value()==text
    with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/goals"),timeout=60000) as sent:
        page.get_by_role("button",name="交给绽",exact=True).click()
    response=sent.value
    assert response.request.post_data_json["text"]==text and response.ok,response.status
    gid=response.json()["id"]
    assert re.fullmatch("g-[a-f0-9]{10}",gid)
    return gid


def details(page,gid):
    card=page.locator('[data-card-id="live-ws-'+gid+'"]').first
    if card.is_visible():
        card.click()
    def button(title):
        return page.get_by_role("button",name=title,exact=True).first
    button("查看分工与进度").or_(button("查看交付")).first.click(timeout=30000)
    return button


def downloads(page,gid,out,*,trial_copy=False,trial_label="下载试用源码"):
    button=details(page,gid)
    button("下载修改前后文件").wait_for(timeout=30000)
    expect(button("签收本次交付")).to_be_visible()
    assert page.get_by_role("button",name="演练签收").count()==0
    if trial_copy:
        with page.expect_download(timeout=90000) as trial:
            button(trial_label).click(timeout=40000)
        trial.value.save_as(out/"trial.zip")
    for name,title in (("changes.zip","下载修改前后文件"),("proof.zip","下载独审核对包"),
                       ("forward.patch","下载修改补丁"),("reverse.patch","下载回退补丁")):
        if name=="forward.patch":
            page.get_by_text("使用 Git 补丁",exact=True).first.click()
        if name=="proof.zip":
            page.get_by_text("查看独审依据",exact=True).first.click()
        with page.expect_download(timeout=90000) as data:
            button(title).click(timeout=40000)
        data.value.save_as(out/name)


def exercise(app,base,browser):
    check=run(app,"check")
    assert check["mode"]=="linux-project-v1"
    print("项目包",check["revision"],"Chromium",browser.version,flush=True)
    auth={}
    for role in ("engineer","reviewer"):
        result=run(app,"identity","--role",role,"--member","fixture-"+role,"--family","test-"+role,"--home",base/role)
        auth[role]=result["public"]
    source=base/"source"
    source.mkdir()
    original={"roster.md":"名册\n","guide/help.txt":"帮助\n","about.txt":"保持不动\n"}
    for name,text in original.items():
        target=source/name
        target.parent.mkdir(exist_ok=True)
        target.write_text(text)
    d=base/"data"
    with serve(app,d,"--source",source,"--engineer",auth["engineer"],"--reviewer",auth["reviewer"]) as link:
        with connected(browser,link,390,allow=["goals"]) as (page,posts):
            gid=submit(page,GOAL)
            assert posts==["launch","goals"]
        stage=d/"work/goals"/gid
        wait_for(stage/"order-1.json")
        assert not (stage/"meta.json").exists()
        assert len(run(app,"orders","--data",d)["goals"])==1
        print("一次提交，关页，收到第一轮工单。",flush=True)
    for number in (1,2):
        with serve(app,d) as link:
            copy=base/("revision"+str(number))
            test=base/("tested"+str(number))
            engineer=["--data",d,"--home",base/"engineer","--goal",gid]
            reviewer=["--data",d,"--home",base/"reviewer","--goal",gid]
            order=run(app,"checkout",*engineer,"--destination",copy)
            assert order["original"]==GOAL and order["round"]==number
            assert (number==1)==(order["previous"] is None)
            for path in ("roster.md","guide/help.txt")[:number]:
                (copy/path).write_text(original[path]+NEXT)
            run(app,"submit",*engineer,"--order",order["order"],"--revision",copy,
                "--summary","补齐两处说明","--why","让用户知道能按姓名查找","--accept","两处均说明输入和清空")
            wait_for(stage/f"trial-{number}.json")
            trial=run(app,"inspect",*reviewer,"--originals",source,"--destination",test)
            assert trial["original"]==GOAL and trial["round"]==number
            observed={k:(test/k).read_text() for k in original}
            expected={k:(text if k=="about.txt" else text+NEXT) for k,text in original.items()}
            matches=observed==expected
            assert matches==(number==2)
            log=base/f"observed-{number}.json"
            log.write_text(json.dumps(dict(expected=expected,actual=observed,passed=matches),ensure_ascii=False))
            decision=run(app,"decide",*reviewer,"--trial",trial["trial"],"--tested",test,"--method","逐字核对三份夹具",
                         "--log",log,"--decision","pass" if matches else "revise","--reason",
                         "两处说明和未改动文件均一致" if matches else "帮助页缺少说明")
            if not matches:
                assert decision["decision"]=="revise"
                wait_for(stage/"order-2.json")
                assert not (stage/"meta.json").exists()
                print("一次真实退回，尚未施工。",flush=True)
            else:
                assert decision["ownerAccepted"] is False
                print("两份文件与清单，审查回执",decision["receiptsSigned"],flush=True)
                wait_for(stage/"verification-report.json",120)
                until=time.monotonic()+80
                report=read_json(stage/"verification-report.json")
                while report.get("verdict")=="PENDING" and time.monotonic()<until:
                    time.sleep(.15)
                    report=read_json(stage/"verification-report.json")
                print("自动核对", {k:report.get(k) for k in
                        ("verdict","task_passed","integrity_passed","automaticDeliveryCheck")},flush=True)
                assert report.get("automaticDeliveryCheck") is True and report.get("verdict")=="PASS"
                assert report.get("task_passed") is True and report.get("integrity_passed") is True,report.get("taskVerdict")
    with serve(app,d) as link:
        with connected(browser,link,1280,allow=["trial-copy","archive","proof"]) as (page,posts):
            try:
                downloads(page,gid,base,trial_copy=True)
            except Exception:
                page.screenshot(path=base/"failed.png")
                print(page.locator("body").inner_text()[-800:].replace(read_json(d/"work/.owner"),"[redacted]"))
                raise
            assert posts==["launch","trial-copy","archive","proof"]
        result=run(app,"verify","--packet",base/"proof.zip","--reviewer",auth["reviewer"])
        changes=(base/"changes.zip").read_bytes()
        assert result["package"]==sha(changes) and result["trial"]==trial["trial"] and result["goal"]==gid
        restored=base/"restored"
        offline=run(app,"trial","--packet",base/"proof.zip","--reviewer",auth["reviewer"],
                    "--source",source,"--destination",restored)
        assert offline==dict(goal=gid,trial=trial["trial"],sourceCount=3,changedCount=2,
                             trialArchiveSha256=sha((base/"trial.zip").read_bytes()))
        with ZipFile(base/"trial.zip") as z:
            assert sorted(z.namelist())==sorted("project/"+name for name in expected)
            for name,text in expected.items():
                assert z.read("project/"+name)==(restored/name).read_bytes()==text.encode()
        with ZipFile(BytesIO(changes)) as z:
            for name in ("roster.md","guide/help.txt"):
                assert z.read("修改前/"+name)==original[name].encode()
                assert z.read("修改后/"+name)==expected[name].encode()
        assert all((source/name).read_text()==text for name,text in original.items())
        assert not (stage/"acceptance.json").exists()
        assert not list((d/"work/private").rglob(".identity"))
        print("独立重开，下载内容与独审核对包一致。未代签收，原件未改变。",flush=True)


if __name__=="__main__":
    os.umask(0o077)
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--app",type=Path,required=True)
    cli.add_argument("--chromium",default="/usr/bin/chromium")
    opts=cli.parse_args()
    with TemporaryDirectory(prefix="zhan-project-") as tmp,sync_playwright() as p:
        browser=p.chromium.launch(executable_path=opts.chromium,args=["--disable-background-networking"])
        try:
            exercise(opts.app.resolve(strict=True),Path(tmp),browser)
        finally:
            browser.close()

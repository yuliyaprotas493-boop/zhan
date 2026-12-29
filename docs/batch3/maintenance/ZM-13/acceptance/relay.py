"""ZM-13. Ordinary installed project, disposable fixture roles only. No owner acceptance."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright
from original import OLD as BASELINE, check as check_baseline

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[4] / "scripts"))
from test_zhan_personal_start import desktop
from test_zhan_personal_intake import OLD, GOAL, FILES, choose_from_page, button, shot
from test_zhan_project_switch import API, SHELF, CREATE, NAME, LocalPage
from test_zhan_project_kit import sha, wait_for

FOLLOW = SHELF + "/follow-ups"
HANDOFF = "返回并接收回件"
AFTER = {
    "i18n/zh-CN.json": '{"paid":"已支付","refunded":"已退款"}\n',
    "help.md": "## 订单状态\n\n已支付、已退款。示例金额为 6.50。\n",
    "i18n/en.json": '{"paid":"Paid","refunded":"Refunded"}\n',
}


def hashes(material):
    return {k: sha(v.encode()) for k, v in material.items()}


def files(root):
    return {f.relative_to(root).as_posix(): sha(f.read_bytes()) for f in root.rglob("*") if f.is_file()}


class Watch(LocalPage):
    def __init__(self, p, link):
        self.actions = []
        self.follow = []
        super().__init__(p, link)

    def guard(self, route):
        r = route.request
        u = urlsplit(r.url)
        if (r.method == "GET" and u.scheme == "http" and not u.fragment and u.netloc == self.origin
                and u.path == FOLLOW and u.query in ("", "view=progress")):
            return route.continue_()
        return super().guard(route)

    def observe(self, res):
        u = urlsplit(res.url)
        if res.request.method == "POST":
            path = u.path
            if path.startswith(API + "personal-intake/"):
                path = API + "personal-intake/selected"
            if path.startswith(API + "deliberations/"):
                path = API + "deliberations/events"
            self.actions.append([path, res.status])
        if u.path == FOLLOW:
            self.follow.append(res)


@contextmanager
def launch(app, home, browser, row, out):
    with desktop(app, home, row, cold=False, default_data=True) as link:
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True,
                                service_workers="block", timezone_id="Asia/Shanghai")
        try:
            w = Watch(page, link)
            row["posts"] = w.actions
            yield w
            assert not w.failures
        except Exception:
            if not page.is_closed() and not urlsplit(page.url).fragment:
                row["diagnosis"] = page.locator("body").inner_text().splitlines()
                page.screenshot(path=out / "interrupted.png")
            raise
        finally:
            page.close()
    assert row["exit"] == 0 and not browser.contexts


def register(w, source, keys):
    p = w.page
    w.allow.extend(("deliberations", "events", "preview"))
    button(p, "说说我的想法").click()
    p.locator("textarea:visible").fill(OLD)
    button(p, "仅讨论").click()
    expect(p.locator(".discussion")).to_contain_text(OLD, timeout=55000)
    button(p, "修改想法").click()
    p.locator(".wish-editor textarea:visible").fill(GOAL)
    button(p, "按新方向考虑").click()
    expect(p.locator(".discussion")).to_contain_text(GOAL, timeout=55000)
    assert w.posts == ["launch", "deliberations", "events"] and not w.reads
    with p.expect_response("**" + SHELF) as listing:
        button(p.locator(".discussion"), "工程项目").click()
    assert listing.value.json() == dict(items=[], blocked=0)
    button(p, "新建工程").click()
    p.get_by_label("项目名称", exact=True).fill(NAME)
    expect(p.get_by_label("工单上限", exact=True)).to_have_value("1")
    p.get_by_label("选择源码目录", exact=True).set_input_files(source)
    p.get_by_label("工程作者公开身份", exact=True).set_input_files(keys["engineer"])
    p.get_by_label("独审员公开身份", exact=True).set_input_files(keys["reviewer"])
    with p.expect_response("**" + SHELF + "/preview", timeout=120000) as preview:
        button(p, "核对授权范围").click()
    assert preview.value.ok
    view = preview.value.json()
    assert view["orders"] == view["remaining"] == 1
    assert {f["path"]:f["sha256"] for f in view["files"]} == hashes(FILES)
    assert all(view[k] == json.loads(Path(v).read_bytes()) for k, v in keys.items())
    assert w.change(CREATE, "create")["preview"] == view["preview"]
    return view


def reopen(w, view, stage, region_link, sample):
    p = w.page
    region = p.locator(".discussion").get_by_role("region", name=NAME, exact=True)
    with p.expect_response("**" + SHELF + "/" + view["id"], timeout=120000) as preview:
        button(region, "核对原工程").click()
    assert preview.value.ok
    current = preview.value.json()
    assert current["remaining"] == 0
    assert all(current[k] == view[k] for k in ("id", "title", "files", "orders", "engineer", "reviewer"))
    expect(button(p, "打开原单")).to_be_visible(timeout=60000)
    prev = w.origin
    with p.expect_response(lambda r: r.url.endswith(API+"workspaces") and
                           urlsplit(r.url).netloc != prev and r.ok, timeout=220000) as workspaces:
        with p.expect_response("**" + API + "workspaces/" + stage.name, timeout=220000) as target:
            data = w.change("打开原单", "reopen")
    assert data == dict(id=view["id"], preview=current["preview"], link=region_link)
    info = workspaces.value.json()
    assert info["projectShelf"]["focusGoal"] == target.value.json()["id"] == stage.name
    assert info["development"]["calls"] == 0
    sample["opened"] = dict(focusGoal=stage.name, calls=0, remaining=0)
    dialog = p.get_by_role("dialog", name="详情", exact=True)
    expect(dialog).to_contain_text(GOAL, timeout=65000)
    return dialog


def submit(cli, home, project, stage):
    args = ["--data", project, "--goal", stage.name, "--home", home/"engineer"]
    copy = home/"amended"
    issue = cli("checkout", *args, "--destination", copy)
    assert OLD not in json.dumps(issue, ensure_ascii=False)
    assert issue["original"] == GOAL and issue["previous"] is None and issue["round"] == 1
    assert files(copy) == hashes(FILES)
    for f in ("i18n/zh-CN.json", "help.md"):
        (copy/f).write_text(AFTER[f], encoding="utf-8")
    assert files(copy) == hashes(AFTER)
    cli("submit", *args, "--order", issue["order"], "--revision", copy, "--summary", "统一退款文案",
        "--why", "订单页与帮助需要相同说法", "--accept", "核对中英文状态、编号和金额")
    return dict(round=issue["round"], originalMatches=True, received=hashes(FILES), submitted=files(copy))


def handoff(w, row, out):
    p = w.page
    button(p, "返回工作台").click()
    button(p, "菜单与对话").click()
    with p.expect_response("**"+SHELF+"/continuation", timeout=120000) as offer:
        button(p, "返回个人空间").click()
    assert offer.value.ok
    terms = offer.value.json()["offer"]
    assert terms["orders"] == terms["unfinished"] == 1 and terms["relay"] is True
    expect(button(p, HANDOFF)).to_be_visible()
    expect(button(p, "确认返回个人空间")).to_be_visible()
    row["returnScreen"] = p.locator("body").inner_text().splitlines()
    shot(p, out/"03-offer.png")
    w.follow.clear()
    w.reads.clear()
    body = w.change(HANDOFF, "continue")
    row["handoffFields"] = sorted(body)
    assert set(body) == {"session", "preview", "relay"} and body["preview"] == terms["preview"]
    assert body["relay"] is True
    row["relay"] = body["relay"]
    assert w.posts == ["launch"] and not w.failures
    row["grantedCount"] = terms["unfinished"]
    return w.origin, len(w.actions)


def follow_summary(w):
    summary = []
    for res in w.follow:
        entry = dict(status=res.status)
        if res.ok:
            try:
                data = res.json()
                entry["blocked"] = data["blocked"]
                entry["items"] = [i["phase"] for i in data["items"]]
            except Exception:
                entry["released"] = True
        summary.append(entry)
    return summary


def personal(w, view, stage, anchor, sample, label, out):
    p = w.page
    if label == "author":
        card = p.locator(".wish-row").filter(has_text=GOAL.splitlines()[0])
        expect(card).to_have_count(1, timeout=120000)
        expect(card).to_contain_text(NAME, timeout=90000)
        sample["card"] = card.inner_text().splitlines()
        if card.get_attribute("aria-expanded") == "false":
            card.click()
        button(p, "查看讨论").click()
    region = p.locator(".discussion").get_by_role("region", name=NAME, exact=True)
    status = region.get_by_role("status")
    want = dict(author="作者", review="独审", delivered="有回件")
    try:
        expect(status).to_contain_text(want[label], timeout=120000)
    finally:
        sample["follow"] = follow_summary(w)
        print(label, "latest follow", sample["follow"][-3:], flush=True)
    expect(button(region, "核对原工程")).to_be_visible()
    sample["details"] = region.inner_text().splitlines()
    sample["status"] = status.inner_text()
    response = w.follow[-1]
    assert response.ok
    body = response.json()
    assert body["blocked"] == 0
    item, = body["items"]
    assert item["id"] == view["id"] and item["title"] == NAME and not item["changed"]
    assert re.fullmatch("[0-9a-f]{64}",item["link"])
    sample["phase"] = item["phase"]
    if label != "delivered":
        assert item["phase"] in {"working", "queued"}
        sample["step"] = item["progress"]["step"]
    assert OLD not in json.dumps(body, ensure_ascii=False) and stage.name not in json.dumps(body)
    assert not any(path in json.dumps(body) for path in FILES)
    sample["fields"] = sorted(item)
    assert (w.origin, len(w.actions)) == anchor and w.posts == ["launch"]
    assert not any(x in (SHELF, SHELF+"/"+view["id"]) for x in w.reads)
    assert not w.failures and stage.name not in p.url
    shot(p, out/{"author":"04-author.png","review":"05-review.png","delivered":"06-delivered.png"}[label])
    assert (label == "delivered") == (item["phase"]=="returned")
    print(label, sample["details"], flush=True)
    return item


def observe_until(w, condition, row, seconds):
    end = monotonic() + seconds
    region = w.page.locator(".discussion").get_by_role("region", name=NAME, exact=True)
    while monotonic() < end:
        if region.count():
            shown = region.inner_text().splitlines()
            if not row or shown != row[-1]:
                row.append(shown)
        if condition():
            return
        w.page.wait_for_timeout(500)
    raise TimeoutError("No completed transition within the observation period")


def read_json(path):
    return json.loads(path.read_bytes())


def fixture_check(cli, home, project, stage, out):
    """Only a disposable test reviewer. Test failures never enter the decision path."""
    assert project.resolve().is_relative_to(home)
    assert files(home/"reference") == hashes(FILES)
    who = ["--data",project,"--goal",stage.name,"--home",home/"reviewer"]
    inspected = home/"fixture-inspection"
    request = cli("inspect", *who, "--originals",home/"reference","--destination",inspected)
    assert request["original"] == GOAL and request["round"] == 1
    assert request["trial"] == read_json(stage/"trial-1.json")
    assert OLD not in json.dumps(request, ensure_ascii=False)
    assert not any(f.is_symlink() for f in inspected.rglob("*"))
    actual = files(inspected)
    log = dict(testOnly=True, userAccepted=False, original=hashes(FILES),
               expected=hashes(AFTER), actual=actual, goal=stage.name, round=1)
    assert actual == hashes(AFTER) == BASELINE["candidate"]["submitted"]
    assert all((inspected/k).read_bytes()==expected.encode() for k,expected in AFTER.items())
    zh = read_json(inspected/"i18n/zh-CN.json")
    en = read_json(inspected/"i18n/en.json")
    assert zh == {"paid":"已支付","refunded":"已退款"} and set(zh)==set(en)=={"paid","refunded"}
    assert (inspected/"i18n/en.json").read_bytes()==(home/"reference/i18n/en.json").read_bytes()
    assert "6.50" in (inspected/"help.md").read_text()
    log.update(keys=sorted(zh), amount="6.50", allBytesMatch=True, englishUnchanged=True)
    log_data = (json.dumps(log, ensure_ascii=False, indent=2)+"\n").encode()
    note = home/"fixture-check.json"
    note.write_bytes(log_data)
    (out/"fixture-check.json").write_bytes(log_data)
    assert note.read_bytes() == log_data and read_json(note) == log
    assert not (stage/"decision-1.json").exists() and not (stage/"acceptance.json").exists()
    # The temporary reviewer only exercises this newly registered three-file project.
    result = cli("decide", *who, "--trial", request["trial"], "--tested", inspected,
                 "--method", "临时测试夹具逐字节比较三个文件，核对中英文编号和金额",
                 "--log", note, "--decision", "pass",
                 "--reason", "测试副本中两处退款文案符合预期，英文、编号、金额和其余内容不变。仅限本次临时测试。")
    assert result["ownerAccepted"] is False and result["receiptsSigned"] == 5
    return dict(testOnly=True, log=sha(log_data), receipts=result["receiptsSigned"], userAccepted=False)


def collect(w, task, home, out):
    assert w.posts == ["launch"]
    expect(button(task,"签收本次交付")).to_be_visible(timeout=90000)
    w.allow.extend(("trial-copy","archive","proof"))
    result = {}
    for name, label in (("trial.zip","下载试用源码"), ("changes.zip","下载修改前后文件"),
                        ("proof.zip","下载独审核对包")):
        if name == "proof.zip":
            task.get_by_text("查看独审依据",exact=True).first.click()
        with w.page.expect_download(timeout=160000) as item:
            button(task,label).click(timeout=80000)
        item.value.save_as(home/name)
        result[name] = sha((home/name).read_bytes())
    shot(w.page, out/"07-downloads.png")
    assert w.posts == ["launch","trial-copy","archive","proof"] and not w.failures
    return result


def offline(cli, home, reviewer, stage, view, row):
    proof = home/"proof.zip"
    report = cli("verify","--packet",proof,"--reviewer",reviewer)
    assert report["goal"]==stage.name and report["trial"]==read_json(stage/"trial-1.json")
    assert report["package"]==row["downloads"]["changes.zip"]
    dest = home/"restored"
    audit = cli("trial","--packet",proof,"--reviewer",reviewer,
                "--source",home/"reference","--destination",dest)
    assert audit == dict(goal=stage.name, trial=report["trial"], sourceCount=3, changedCount=2,
                         trialArchiveSha256=row["downloads"]["trial.zip"])
    assert files(dest) == hashes(AFTER)
    with ZipFile(proof) as archive:
        trial = json.loads(archive.read("trial.json"))
        assert trial["original"] == GOAL and trial["goal"] == stage.name
        assert trial["reviewer"] == view["reviewer"] and trial["submission"]["engineer"] == view["engineer"]
        assert "modelReview" not in json.loads(archive.read("evidence.json"))
        signed = [n for n in archive.namelist() if n.endswith(".sig")]
        assert len(signed)==row["fixture"]["receipts"] and all(archive.read(n) for n in signed)
        assert sha(archive.read("changes.zip"))==row["downloads"]["changes.zip"]
    with ZipFile(home/"trial.zip") as archive:
        assert sorted(archive.namelist())==sorted("project/"+k for k in FILES)
        for name, wanted in AFTER.items():
            assert archive.read("project/"+name)==wanted.encode()==(dest/name).read_bytes()
    with ZipFile(home/"changes.zip") as archive:
        for k in ("help.md","i18n/zh-CN.json"):
            assert archive.read("修改前/"+k)==FILES[k].encode()
            assert archive.read("修改后/"+k)==AFTER[k].encode()
    row["offline"] = dict(files=files(dest), receipts=len(signed), verified=True, changedCount=2)


def exercise(app, home, browser, cli, row, out):
    assert BASELINE["wish"] == GOAL and BASELINE["title"] == NAME
    assert hashes(FILES) == BASELINE["candidate"]["received"]
    assert hashes(AFTER) == BASELINE["candidate"]["submitted"]
    for dest in (home/"source", home/"reference"):
        for name, data in FILES.items():
            f = dest/name
            f.parent.mkdir(exist_ok=True, parents=True)
            f.write_bytes(data.encode())
        assert files(dest) == hashes(FILES)
    keys = {role:cli("identity","--role",role,"--member","fixture-"+role,"--family","test-"+role,
                     "--home",home/role)["public"] for role in ("engineer","reviewer")}
    assert all(Path(value).resolve().is_relative_to(home/role) for role,value in keys.items())
    with launch(app, home, browser, row["app"], out) as w:
        view = register(w, home/"source", keys)
        project, = (home/".local/share/zhan").glob("zhan-projects-*/"+view["id"]+"/project")
        assert project.resolve().is_relative_to(home)
        row["initial"] = cli("orders", "--data", project)
        assert row["initial"] == dict(limit=1, goals=[])
        gid = row["goal"] = choose_from_page(w.page,w.posts,w.allow,out)
        stage = project/"work/goals"/gid
        wait_for(stage/"order-1.json", 160)
        row["order"] = sha((stage/"order-1.json").read_bytes())
        assert not (stage/"trial-1.json").exists()
        anchor = handoff(w, row, out)
        personal(w,view,stage,anchor,row["author"],"author",out)
        assert not (stage/"trial-1.json").exists()
        start = monotonic()
        row["candidate"] = submit(cli, home, project, stage)
        assert row["candidate"] == BASELINE["candidate"]
        observe_until(w, lambda: (stage/"trial-1.json").exists(), row["changes"], 320)
        row["trialMsFromCheckout"] = round(1000 * (monotonic()-start))
        row["trial"] = sha((stage/"trial-1.json").read_bytes())
        print("Trial created without opening project", stage.name, flush=True)
        personal(w,view,stage,anchor,row["review"],"review",out)
        assert not (stage/"acceptance.json").exists() and not (stage/"decision-1.json").exists()
        assert not (stage/"meta.json").exists()
        assert all("打开原单继续核对" not in "".join(lines) for lines in row["changes"])
        row["fixture"] = fixture_check(cli,home,project,stage,out)
        print("Approved isolated fixture after file checks; receipts", row["fixture"]["receipts"], flush=True)
        start = monotonic()
        report = stage/"verification-report.json"
        observe_until(w, lambda: report.exists() and read_json(report)["verdict"]!="PENDING",
                      row["changes"], 540)
        row["deliveryMsFromDecision"] = round(1000 * (monotonic()-start))
        result = read_json(report)
        row["automatic"] = {k:result.get(k) for k in
                            ("verdict","task_passed","integrity_passed","automaticDeliveryCheck")}
        assert row["automatic"] == dict(verdict="PASS",task_passed=True,integrity_passed=True,
                                         automaticDeliveryCheck=True)
        assert result["verifiedCapsule"]==read_json(stage/"meta.json")["capsule"]["integrity"]
        target = personal(w,view,stage,anchor,row["delivered"],"delivered",out)
        row["untilDelivery"] = list(w.actions)
        assert not any(path.endswith("/reopen") for path,_ in w.actions)
        assert sum(path.endswith("/continue") for path,_ in w.actions)==1
        assert sum(path.endswith("/selected") for path,_ in w.actions)==1
        assert len(w.actions)==anchor[1] and w.origin==anchor[0]
        row["beforeOpen"] = cli("orders","--data",project)
        assert row["beforeOpen"] == dict(limit=1, goals=[dict(goal=gid,stage="completed")])
        assert not (stage/"acceptance.json").exists()
        stable = {name:sha((stage/name).read_bytes()) for name in
                  ("order-1.json","trial-1.json","decision-1.json","verification-report.json","meta.json")}
        assert row["order"]==stable["order-1.json"] and row["trial"]==stable["trial-1.json"]
        row["beforeDownloads"] = stable
        print("Verified completion in personal space; now opening only to download", gid, flush=True)
        task = reopen(w, view, stage, target["link"], row)
        row["downloads"] = collect(w,task,home,out)
    row["end"] = cli("orders","--data",project)
    assert row["end"] == row["beforeOpen"]
    assert all(sha((stage/k).read_bytes())==v for k,v in stable.items())
    offline(cli,home,keys["reviewer"],stage,view,row)
    assert files(project/"samples") == files(home/"source") == files(home/"reference") == hashes(FILES)
    assert list(stage.glob("order-*.json"))==[stage/"order-1.json"]
    assert not (stage/"acceptance.json").exists()
    assert not list((project/"work/private/reuse-requests").glob("*.json"))
    row.update(sourcesIntact=True, ownerAccepted=False, modelReview=False, fixtureOnly=True)


def run(app, out, revision, package):
    assert not sys.flags.optimize
    os.umask(0o077)
    check_baseline()
    out.mkdir(mode=0o700)
    archive, = app.parent.parent.glob("*.zip")
    assert sha(archive.read_bytes()) == package
    with ZipFile(archive) as bundle:
        for entry in bundle.infolist():
            if not entry.is_dir():
                assert (app.parent.parent/entry.filename).read_bytes()==bundle.read(entry)
    row = dict(revision=revision,package=package,chromium=None,criteria=sha((HERE/"criteria.md").read_bytes()),
               app={}, author={}, review={}, delivered={}, changes=[], title=NAME, wish=GOAL)
    with TemporaryDirectory(dir="/tmp", prefix="zm13-relay-") as tmp, sync_playwright() as pw:
        home = Path(tmp)
        env = dict(PATH=os.defpath, LANG="C.UTF-8", HOME=tmp, TMPDIR=tmp)
        def cli(*parts):
            assert parts[0] in {"check","identity","orders","checkout","submit","inspect","decide","verify","trial"}
            r = subprocess.run([sys.executable,"-IB",app,*parts],cwd=home,env=env,
                               capture_output=True,timeout=300)
            assert r.returncode==0, (parts[0],r.returncode)
            stdout = r.stdout
            if parts[0]=="decide":
                stdout = stdout[stdout.index(b"{"):]
            return json.loads(stdout)
        assert cli("check")["revision"]==revision
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium",env=env,
                                     args=["--disable-background-networking"])
        row["chromium"] = browser.version
        try:
            exercise(app,home,browser,cli,row,out)
        except Exception as exc:
            row["interrupted"] = type(exc).__name__
            raise
        finally:
            browser.close()
            file = "partial.json" if "interrupted" in row else "result.json"
            (out/file).write_text(json.dumps(row,ensure_ascii=False,indent=2)+"\n",encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("revision")
    parser.add_argument("package")
    args = parser.parse_args()
    run(args.app.resolve(),args.out,args.revision,args.package)

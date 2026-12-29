"""Drive only the extracted local trial with six synthetic, non-sensitive files."""
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import pty
import signal
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


ORIGINAL = "2f8ad70e338c06d4412cc7e89ad70765e71c7e619c8387b4af7bb4c3f4e4f406"
FIXED = "30acf3b577446b82aba5eb96f7345fe4f0444f367b3c34b904e2df6b9fb902d6"
VERSIONS = {ORIGINAL:"0c0d1b63049a0fd98ba34bca59c972c9e77483e6", FIXED:"385615749604c545c08b07c4005ac65cc54dc8b9"}
ORDER = "交接前查重并生成校验清单"
TEXT = "演练专用材料。先核对文件，不删除。\n".encode()
BINARY = bytes(range(256)) + b"\x00\xff"
SAMPLES = {"交接/目录副本.txt":TEXT, "原稿/目录.txt":TEXT, "原稿/色带.bin":BINARY,
           "交接/色带副本.bin":BINARY, "空白.txt":b"", "说明.md":"本地交接练习。\n".encode()}


def digest(raw):
    return sha256(raw).hexdigest()


def contents(folder):
    return {p.relative_to(folder).as_posix():p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@contextmanager
def service(base, initial):
    master, slave = pty.openpty()
    cmd = [sys.executable,"start.py","--port","0","--data",str(base/"trial")]
    if initial:
        cmd.extend(["--sample-dir",str(base/"自选资料")])
    env = dict(HOME=str(base), TMPDIR=str(base), PATH="/usr/bin:/bin", LANG="C.UTF-8")
    server = subprocess.Popen(cmd,cwd=base/"zhan-local",env=env,stdout=slave,stderr=subprocess.PIPE)
    os.close(slave)
    with os.fdopen(master, "r", encoding="utf-8") as tty:
        try:
            for line in tty:
                if "#launch=" in line:
                    link = line.strip()
                    assert urlsplit(link).hostname == "127.0.0.1"
                    yield link
                    break
            else:
                raise RuntimeError("No terminal link")
        finally:
            if server.poll() is None:
                server.send_signal(signal.SIGINT)
            _,msg = server.communicate(timeout=15)
            assert server.returncode == 0
            assert "使用 6 份封存样例".encode() in msg and "默认公钥没有可用签署人".encode() in msg


def observe(browser, link, output, initial, fixed):
    page = browser.new_page(viewport={"width":390, "height":844},has_touch=True,is_mobile=True,
                            timezone_id="Asia/Shanghai")
    page.set_default_timeout(9000)
    errors, posts = [], []
    origin = urlsplit(link).netloc

    sent = []

    def route(intercept):
        url = urlsplit(intercept.request.url)
        if url.scheme != "http" or url.netloc != origin or any(k in url.query for k in ("launch=","token=")):
            errors.append("unexpected request")
            return intercept.abort()
        if intercept.request.method == "POST":
            sent.append(url.path.split("/")[-1])
        intercept.continue_()

    def record(response):
        if response.request.method == "POST":
            posts.append((urlsplit(response.url).path.split("/")[-1],response.status))

    def shot(name):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        body = page.locator("body").inner_text()
        assert not any(s in body for s in ("launch=","/workspace/","Bearer ","127.0.0.1", "stage_e_session"))
        page.screenshot(path=output/(name+".png"),animations="disabled")

    def click(name):
        page.get_by_role("button",name=name,exact=True).click()

    page.route("**/*",route)
    page.on("response",record)
    page.on("pageerror",lambda e:errors.append(type(e).__name__))
    page.on("dialog",lambda d:(errors.append(d.type),d.dismiss()))
    try:
        page.goto(link, wait_until="commit")
        expect(page.get_by_text("任务",exact=True)).to_be_visible()
        assert page.url.endswith("/stage-e-genui.html")
    except Exception:
        raise RuntimeError("One-time browser connection failed") from None
    cookie, = [c for c in page.context.cookies() if c["name"] == "stage_e_session"]
    assert cookie["httpOnly"] and cookie["sameSite"] == "Strict"
    page.reload()
    expect(page.get_by_text("任务",exact=True)).to_be_visible()
    assert posts == [("launch",200)]
    if initial:
        expect(page.get_by_text("帮你从 6 份文件里",exact=False)).to_be_visible()
        shot("home")
        click("查看文件核对选项")
        click("核对交接资料")
        expect(page.locator("#wish")).to_have_value(ORDER)
        expect(page.locator(".wish-form")).to_contain_text("只读核对 6 份文件")
        if fixed:
            expect(page.get_by_text("本次演练没有独立签署人。核对后会停在待审。")).to_be_visible()
        else:
            assert "签署人" not in page.locator(".wish-form").inner_text()
        shot("choice")
        with page.expect_response(lambda r:r.url.endswith("/api/stage-e/goals")) as created:
            click("开始办理")
        view = created.value.json()
        assert created.value.status == 200 and view["text"] == ORDER
        assert view["status"] == "running"
        page.close()
        assert posts == [("launch",200),("intent-preview",200),("goals",200)]
    else:
        expect(page.get_by_text("演练未连接独审员",exact=False)).to_be_visible()
        card = page.locator('[data-card-id^="live-ws-"]')
        expect(card).to_have_count(1)
        shot("resumed")
        card.dblclick()
        sheet = page.get_by_role("dialog",name="详情")
        expect(sheet).to_contain_text("继续等待也不会通过")
        if fixed:
            expect(sheet).to_contain_text("本次演练没有独立签署人")
            expect(sheet).not_to_contain_text("默认样例")
        else:
            expect(sheet).to_contain_text("默认样例没有签署人")
        assert not sheet.locator("a[download]").count()
        assert not sheet.get_by_text("演练签收",exact=True).count()
        shot("waiting")
        page.reload()
        expect(page.get_by_text("演练未连接独审员",exact=False)).to_be_visible()
        page.get_by_label("记一件事").click()
        form = page.locator(".wish-form")
        expect(form).to_contain_text("这批文件已安排核对")
        assert not form.get_by_role("button",name="核对交接资料").count()
        shot("used")
        goals = [ORDER,"查找内容相同的文件","生成项目文件校验清单"]
        if fixed:
            goals += ["  " + goal + "  " for goal in goals]
        for i,goal in enumerate(goals):
            if fixed and i:
                page.get_by_label("记一件事").click()
            field = page.locator("#wish")
            field.fill(goal)
            primary = form.get_by_role("button",name="查看任务" if fixed else "开始办理",exact=True)
            expect(primary).to_be_enabled()
            if i == 0:
                shot("typed-again")
            if fixed:
                expect(form.get_by_role("button",name="开始办理")).to_have_count(0)
                expect(form.get_by_role("button",name="仅讨论")).to_be_enabled()
                primary.click()
                expect(form).to_have_count(0)
                expect(card).to_have_count(1)
                expect(card).to_contain_text(ORDER)
                expect(card).to_be_visible()
        if fixed:
            print("PASS three claimed objectives (also trimmed) reopen task list without resubmitting")
        else:
            print("No shortcuts left. Manually typed combined and both single objectives still enabled. No resubmission.")
            click("取消")
        page.close()
        assert posts == [("launch",200)]
    assert sent == [name for name,_ in posts]
    assert not errors
    print("start" if initial else "reopen",posts,"PASS")


def metadata(data):
    path, = (data/"work/goals").glob("*/meta.json")
    return json.loads(path.read_bytes())


def check(data):
    work = data/"work"
    assert contents(data/"samples") == SAMPLES
    hashes = {k:digest(v) for k,v in SAMPLES.items()}
    seal = digest(json.dumps(hashes,sort_keys=True,ensure_ascii=False).encode())
    assert (data/"trial-samples.sha256").read_text() == seal
    m = metadata(data)
    a = json.loads((work/"authority.json").read_bytes())
    assert a["rehearsal"] and m["status"] == "awaiting_review" and m["text"] == ORDER
    assert not m["modelCalls"] and not m["deliverable"] and not list(work.glob("goals/*/acceptance.json"))
    assert len(m["proposal"]["units"]) == 7 and m["proposal"]["units"][-1]["id"] == "index"
    assert m["attempts"] == {f"file-{i+1}":1 for i in range(6)}
    assert len(m["delegation"]["pending"]) == len(m["delegation"]["history"]) == 6
    ref = m["proposal"]["units"][0]["run"]["input"]["plan_ref"]
    plan_raw = (work/"records"/ref).read_bytes()
    kind,plan = json.loads(plan_raw)
    assert digest(plan_raw) == ref and kind == "plan"
    assert plan["report"] == "handover" and plan["objective"] == ORDER
    assert {e["path"]:e["sha256"] for e in plan["inventory"]} == hashes
    roots = work/"private"
    receipts = {p.stem:p for p in roots.glob("units/*/runtime/receipts/*.json")}
    requests = list((roots/"review-requests").glob("*.json"))
    assert not list((roots/"review-requests").glob("*.sig"))
    assert len(requests) == len(receipts) == 6
    refs = {}
    for file in requests:
        raw = file.read_bytes()
        assert digest(raw) == file.stem
        req = json.loads(raw)
        assert req["public_key"] == a["reviewer"]["public_key"]
        c = req["check"]
        assert req["plan_ref"] == ref
        refs[c["key"]["invocation_id"]] = c, file.stem
    with closing(sqlite3.connect((roots/"budget-ledger.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
        assert db.execute("select settled,spent,unknown_usage from totals").fetchall() == [(6,0,0)]
        assert {r[0] for r in db.execute("select invocation from leases where status='settled'")} == set(receipts)
    rows = {}
    for history in m["delegation"]["history"]:
        assert history["settled"] and history["phase"] == "awaiting_review"
        iid = history["invocation_id"]
        source = sorted(hashes)[int(history["unit_id"].split("-")[1])-1]
        c,request = refs[iid]
        descriptor = json.dumps(dict(path=source,sha256=hashes[source]),sort_keys=True)
        reference = digest(json.dumps(["source",dict(text=descriptor)],separators=(",",":")).encode())
        assert c["inputs"] == [dict(ref=reference,sha256=hashes[source],size=len(SAMPLES[source]))]
        assert c["key"]["goal_id"] == m["goalId"] and c["key"]["unit_id"] == history["unit_id"]
        raw = receipts[iid].read_bytes()
        receipt = json.loads(raw)
        assert c["receipt_sha256"] == digest(raw) and receipt["invocationId"] == iid
        assert receipt["status"] == "succeeded" and receipt["capabilityId"] == "fn.sha256"
        assert receipt["output"] == hashes[source] == c["inputs"][0]["sha256"]
        rows[source] = dict(bytes=len(SAMPLES[source]),sha256=hashes[source],receipt=digest(raw),request=request)
    assert set(rows) == set(SAMPLES)
    return (m["goalId"],rows,seal)


def run(archive, output, base):
    checksum = digest(archive.read_bytes())
    assert checksum in VERSIONS
    subprocess.run(["unzip","-q",str(archive),"-d",str(base)],check=True)
    manifest = json.loads((base/"zhan-local/manifest.json").read_bytes())
    assert manifest["revision"] == VERSIONS[checksum]
    print("ZIP",checksum,"revision",manifest["revision"])
    source = base/"自选资料"
    for name, raw in SAMPLES.items():
        f=source/name
        f.parent.mkdir(parents=True,exist_ok=True)
        f.write_bytes(raw)
    data = base/"trial"
    with sync_playwright() as pw:
        for initial in (True,False):
            with service(base,initial) as link:
                browser = pw.chromium.launch(executable_path="/usr/bin/chromium")
                print("Chromium",browser.version,"390x844")
                observe(browser,link,output,initial,checksum == FIXED)
                closed = metadata(data)
                print("page closed",closed["status"],"receipts",len(closed["receipts"]))
                browser.close()
                deadline = monotonic()+20
                while metadata(data)["status"] != "awaiting_review" and monotonic()<deadline:
                    sleep(.1)
                assert metadata(data)["status"] == "awaiting_review"
            if initial:
                original = check(data)
                assert contents(source) == SAMPLES
                moved = source.rename(base/"已移走")
                print("6 originals moved after service stopped")
    assert not source.exists() and contents(moved) == SAMPLES
    assert check(data) == original
    _,rows,seal = original
    (output/"evidence.json").write_text(json.dumps(dict(seal=seal,files=rows),ensure_ascii=False,indent=2)+"\n")
    print("PASS moved originals, sealed copies, one goal, 6 receipts and requests unchanged, 6 settled, no signatures, delivery or acceptance")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    os.umask(0o077)
    for key in ("DEBUG","PWDEBUG"):
        os.environ.pop(key,None)
    archive,out = map(Path,sys.argv[1:])
    out.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory() as temp:
        run(archive.resolve(),out.resolve(),Path(temp).resolve())

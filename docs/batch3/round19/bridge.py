"""Pass only the known public workbook draft to a fresh, unsigned V9 local trial."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import sync_playwright, expect
from stage_e.costs import parse

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from test_zhan_local_kit import connect, serve

DRAFT = "7d68a137f0eabe2ee528d252cd7a151722fe4d7e92d81e1524fcc15419ed9d55"
ASK = "请帮我比较这几种方案的总成本"


def get(page, path):
    status, result = page.evaluate("""async path => {
      const r = await fetch('/api/stage-e/' + path, {credentials:'same-origin',cache:'no-store'});
      return [r.status, await r.json()];
    }""",path)
    assert status == 200, (path.split("/")[0],status)
    return result


def begin(browser, base, params):
    with serve(base, sys.executable, options=params) as (url, key):
        page, blocked = connect(browser, url, key)
        posts, errors = [], []
        page.on("dialog", lambda d: (errors.append(d.type),d.dismiss()))
        page.on("pageerror", lambda e: errors.append(type(e).__name__))
        def monitor(r):
            if r.request.method == "POST":
                posts.append((urlsplit(r.url).path.rsplit("/",1)[-1],r.status))
        page.on("response",monitor)
        page.get_by_role("button",name="说说我的想法").click()
        page.locator("#wish").fill(ASK)
        start = monotonic()
        with page.expect_response(lambda r: r.url.endswith("/api/stage-e/goals")) as created:
            page.get_by_role("button", name="交给绽",exact=True).click()
        view = created.value.json()
        first = (monotonic()-start)*1000
        assert view["status"] == "running" and view["text"] == ASK
        assert not errors and not blocked and posts == [("intent-preview",200),("goals",200)], posts
        page.close()
        work = base/"demo/work"
        record = work/"goals"/view["id"]/"meta.json"
        initial = json.loads(record.read_bytes())
        print("One click to admission ms",round(first,2),"receipts at close",len(initial["receipts"]),flush=True)
        while monotonic() < start+35:
            meta = json.loads(record.read_bytes())
            if meta["status"] != "running":
                break
            sleep(.05)
        assert meta["status"] == "awaiting_review",meta["status"]
        print("At review ms",round((monotonic()-start)*1000,2),"receipts",len(meta["receipts"]))
        assert len(meta["receipts"]) == 5 and "index" not in meta["receipts"] and not meta["modelCalls"]
        assert not list(work.glob("goals/*/acceptance.json"))
        return view["id"]


def resume(browser, base, gid, materials, output):
    work = base/"demo/work"
    before = {p.name: p.read_bytes() for p in (base/"demo/samples").iterdir()}
    assert before == materials
    ref = json.loads((work/"order.json").read_bytes())
    raw = (work/"records"/ref).read_bytes()
    assert sha256(raw).hexdigest() == ref
    kind, plan = json.loads(raw)
    assert kind == "plan" and plan["report"] == "costs" and plan["costBasis"] == parse(materials)
    with serve(base,sys.executable) as (url, key):
        page, blocked = connect(browser,url,key)
        expect(page.locator('[data-card-id^="live-ws-"]')).to_have_count(1)
        view = get(page,"workspaces/"+gid)
        state = view["projectDelivery"]
        assert state["rehearsal"] and state["trialNoSigner"] and state["automatic"]
        assert not state["verified"] and not state["accepted"]
        assert view["status"] == "awaiting_review" and view["executionFacts"]["receiptCount"] == 5
        assert sum(x["receipts"] for x in state["participants"]) == 5
        assert len(get(page,"workspaces")["workspaces"]) == 1
        assert get(page,"workspaces/"+gid+"/verify")["verdict"] == "PENDING"
        assert not get(page,"deliberations")["items"] and not blocked
        assert len(list(work.glob("private/review-requests/*.json"))) == 5
        assert not list(work.glob("private/review-requests/*.sig"))
        expect(page.locator('[data-card-id^="live-ws-"]')).to_have_count(1)
        assert not page.get_by_role("button",name="查看交付",exact=True).count()
        page.screenshot(path=output/"reopen.png",animations="disabled")
        print("PASS same inputs, same budget and quotes, one goal after restart,",len(state["participants"]),
              "participants, 5 requests, 0 approvals, 0 owner acceptances, 0 model calls")
        page.close()


def main(kit, digest, draft, output):
    assert sha256(kit.read_bytes()).hexdigest() == digest and sha256(draft.read_bytes()).hexdigest() == DRAFT
    output.mkdir(exist_ok=True)
    print("kit",digest,"draft",DRAFT)
    with TemporaryDirectory() as path, sync_playwright() as pw:
        folder = Path(path)
        with ZipFile(kit) as z:
            assert not z.testzip()
            z.extractall(folder)
        with ZipFile(draft) as z:
            assert not z.testzip()
            body = {name:z.read(name) for name in z.namelist()}
            z.extractall(folder/"quotes")
        print("revision",json.loads((folder/"zhan-local/manifest.json").read_bytes())["revision"])
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH", "/usr/bin/chromium"))
        print("Chromium",browser.version)
        gid = begin(browser,folder,("--compare-costs", "--sample-dir", str(folder/"quotes")))
        resume(browser,folder,gid,body,output)
        browser.close()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run with assertions")
    os.umask(0o077)
    main(Path(sys.argv[1]).resolve(),sys.argv[2],Path(sys.argv[3]).resolve(),Path(sys.argv[4]).resolve())

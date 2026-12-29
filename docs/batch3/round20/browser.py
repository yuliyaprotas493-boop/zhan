"""One bounded local V9 rehearsal. No demo keys, signing, owner acceptance, or quote sourcing."""
import json
import os
from pathlib import Path
import pty
import signal
import subprocess
import sys
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"round17"))
sys.path.insert(0, str(HERE.parents[2]/"scripts"))
from browser import visit
from test_zhan_local_kit import connect


def start(case, width, mode):
    restart = mode=="restart"
    assert (case/"demo").exists() == restart
    master, slave = pty.openpty()
    args = [sys.executable, "start.py", "--data", str(case/"demo"), "--port", "0"]
    if not restart:
        args.extend(["--compare-costs", "--sample-dir", str(case/"quotes")])
    if mode == "start":
        args.extend(["--reviewer", str(case/"reviewer.json")])
    server = subprocess.Popen(args, stdout=slave, cwd=case/"zhan-local",
                              env={k:v for k,v in os.environ.items() if k != "PYTHONPATH"})
    os.close(slave)
    (case/"server.pid").write_text(str(server.pid))
    try:
        with os.fdopen(master, "r", encoding="utf-8") as stream:
            for raw in stream:
                link = raw.strip()
                if "#launch=" not in link:
                    continue
                parsed = urlsplit(link)
                assert parsed.hostname == "127.0.0.1" and not parsed.query
                (case/"local-port").write_text(str(parsed.port))
                if restart:
                    print("Service restarted without submitting an order.",flush=True)
                    return server.wait()
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH", "/usr/bin/chromium"))
                    visit(case, "start", browser, link, width)
                    browser.close()
                print("Service running. Browser closed. No reviewer access from this client.",flush=True)
                return server.wait()
        raise RuntimeError("no terminal link")
    finally:
        if server.poll() is None:
            server.send_signal(signal.SIGINT)
            server.wait(timeout=15)


def read(page, path):
    status, data = page.evaluate("""async name => {
      const reply = await fetch('/api/stage-e/'+name,{credentials:'same-origin',cache:'no-store'});
      return [reply.status,await reply.json()];
    }""", path)
    assert status == 200, status
    return data


def look(case, phase, width, browser):
    folder = case/"demo/work"
    shots = case/"screens"
    shots.mkdir(exist_ok=True)
    meta, = folder.glob("goals/*/meta.json")
    assert json.loads((folder/"authority.json").read_bytes())["rehearsal"] is True
    url = "http://127.0.0.1:"+str(int((case/"local-port").read_text()))+"/stage-e-genui.html"
    page, blocked = connect(browser,url,json.loads((folder/".owner").read_bytes()), width)
    errors, writes = [], []
    page.on("pageerror", lambda exc: errors.append(type(exc).__name__))
    page.on("dialog", lambda d: (errors.append(d.type),d.dismiss()))
    page.on("request", lambda req: writes.append(urlsplit(req.url).path.split("/")[-1]) if req.method=="POST" else None)

    def snap(name):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=shots / f"{width}-{phase}-{name}.png", animations="disabled")

    def click(name):
        page.get_by_role("button",name=name,exact=True).click()

    try:
        item = page.locator('[data-card-id^="live-ws-"]')
        expect(item).to_have_count(1)
        current = read(page,"workspaces/"+meta.parent.name)
        state = current["projectDelivery"]
        work = state["work"]
        assert not state["accepted"] and state["automatic"] and state["rehearsal"]
        assert work["kind"] == "costs" and work["checked"] == work["inputCount"] == 5
        print(phase, width, "workers",len(state["participants"]),work,flush=True)
        sheet = page.get_by_role("dialog",name="详情")
        if phase in ("files","unsigned","summary","recheck"):
            assert not state["verified"] and current["status"] == "awaiting_review" and not work["unsettled"]
            assert bool(state.get("trialNoSigner")) == (phase=="unsigned")
            expect(page.get_by_role("button",name="查看交付")).to_have_count(0)
            if phase in ("files","unsigned"):
                assert work["pendingInputs"] == 5 and not work["summaryReady"] and not work["pendingSummary"]
                expect(page.get_by_text("5 份材料已校验，尚未汇总成本。",exact=False)).to_be_visible()
            if phase == "unsigned":
                expect(page.get_by_text("演练未连接独审员", exact=False)).to_be_visible()
            if phase == "summary":
                assert work["summaryReady"] and work["pendingSummary"]
                expect(page.get_by_text("成本报告已生成，等待独审",exact=False)).to_be_visible()
            if phase == "recheck":
                assert work["summaryReady"] and not work["pendingSummary"] and work["pendingInputs"] == 5
                expect(page.get_by_text("复核 5 份材料",exact=False)).to_be_visible()
            snap("home")
            item.dblclick()
            expect(sheet).to_contain_text("已核对材料　5/5 份")
            if phase in ("files","unsigned"):
                expect(sheet).to_contain_text("待独审材料　5 份")
            if phase == "unsigned":
                expect(sheet).to_contain_text("任命常设席位不会授予本单签署权")
            expect(sheet.get_by_role("button",name="演练签收")).to_have_count(0)
            expect(sheet.get_by_text("下载成本报告",exact=True)).to_have_count(0)
            snap("detail")
            if phase == "unsigned":
                sheet.get_by_text("查看执行记录与费用").click()
                expect(sheet).to_contain_text("本机执行，零费用")
                expect(sheet).to_contain_text("回执　5")
                snap("records")
        else:
            assert phase=="delivery" and state["verified"] and work["summaryReady"]
            assert not work["pendingSummary"] and not work["pendingInputs"]
            click("查看交付")
            region = sheet.get_by_role("region",name="总成本比较")
            expect(region).to_contain_text("总预算 ¥1,000.05")
            region.get_by_role("slider").press("End")
            expect(region).to_contain_text("最低 ¥961.32")
            expect(region.locator(".best")).to_contain_text("按季租用")
            region.scroll_into_view_if_needed()
            snap("cost")
            with page.expect_download() as got:
                sheet.get_by_text("下载成本报告",exact=True).click()
            export = got.value.path().read_bytes()
            assert json.loads(export) == current["deliverable"]["costs"]
            (shots/"COSTS.json").write_bytes(export)
            expect(sheet.get_by_role("button",name="演练签收")).to_have_count(1)
        person = state["participants"][0 if phase in ("delivery","files","unsigned") else -1]
        click(person["name"]+" · "+str(person["receipts"])+" 份")
        panel = page.get_by_role("region", name="成员档案")
        expect(panel).to_contain_text("按预算比较方案总成本")
        expect(panel).not_to_contain_text("生成项目文件校验清单")
        expect(panel).to_contain_text("按月比较" if phase=="delivery" else "预算或报价")
        snap("profile")
        click("打开这项任务 →")
        expect(sheet).to_contain_text("请帮我比较这几种方案的总成本")
        recorded = json.loads(meta.read_bytes())
        assert not recorded["modelCalls"] and not list(folder.glob("goals/*/acceptance.json"))
        assert not errors and not blocked and not writes, (errors,blocked,writes)
        print("PASS",browser.version,phase,width,"task → member → task, zero writes after connection",flush=True)
    finally:
        page.close()


if __name__ == "__main__":
    os.umask(0o077)
    folder = Path(sys.argv[1]).resolve()
    arg = sys.argv[2]
    size = int(sys.argv[3])
    if arg in ("start","no-signer","restart"):
        sys.exit(start(folder,size,arg))
    with sync_playwright() as engine:
        b = engine.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH", "/usr/bin/chromium"))
        look(folder,arg,size,b)
        b.close()

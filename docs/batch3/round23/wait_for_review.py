"""Read a real local rehearsal with a signed verdict and delayed evidence. Do not submit, approve or sign."""
from hashlib import sha256
from pathlib import Path
import json
import re
import sqlite3
import sys
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect

sys.path.insert(0,str(Path(__file__).resolve().parents[3]/"scripts"))
from test_zhan_local_kit import connect


def snapshot(d):
    work = d/"work"
    folder, = (work/"goals").glob("g-*")
    read = lambda path: json.loads(path.read_bytes())
    assert read(work/"authority.json")["rehearsal"] is True
    trial = read(folder/"trial-1.json")
    inbox = work/"private/trial-requests"
    assert not any((folder/name).exists() for name in ("meta.json","approved-plan.json","decision-1.json",
                    "development-stop.json","requested-2.json","acceptance.json","verification-report.json"))
    assert not (inbox/(trial+".evidence")).exists()
    packet = inbox/(trial+".json")
    decision = packet.with_suffix(".decision")
    assert read(packet)["protocol"]=="zhan.change.trial.v2"
    assert read(decision)["record"]["request"] == trial == sha256(packet.read_bytes()).hexdigest()
    assert not list((work/"private/review-requests").glob("*.json"))
    ledger = work/"private/budget-ledger.sqlite3"
    with sqlite3.connect(ledger.as_uri()+"?mode=ro",uri=True,timeout=1) as conn:
        assert conn.execute("PRAGMA quick_check").fetchall()==[("ok",)]
        leases, = conn.execute("SELECT count(*) FROM leases").fetchone()
        spent,unknown,settled=conn.execute("SELECT spent,unknown_usage,settled FROM totals").fetchone()
    assert settled==leases==1 and not unknown
    return dict(goal=folder.name,trial=trial,decision=sha256(decision.read_bytes()).hexdigest(),
                proposal=read(folder/"proposal-1.json"),leases=leases,settled=settled,tokens=spent,
                written=False,accepted=False)


def check(d,width,out):
    assert __debug__ and d.is_absolute() and width in (390,1366)
    before=snapshot(d)
    url, = set(re.findall(r"http://127\.0\.0\.1:\d+/stage-e-genui\.html", d.with_suffix(".log").read_text()))
    with sync_playwright() as pw:
        b=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
        try:
            key=json.loads((d/"work/.owner").read_bytes())
            p,blocked=connect(b,url,key,width)
            writes=[]
            p.on("request",lambda r:writes.append(urlsplit(r.url).path) if r.method=="POST" else None)
            card=p.locator('[data-card-id="live-ws-'+before["goal"]+'"]').first
            if card.is_visible():
                card.click()
            p.get_by_role("button",name="查看分工与进度",exact=True).first.click()
            note=p.get_by_text("已收到独审结论，正在等原始验证记录。收齐后自动继续，无需重新提交。",exact=True).first
            expect(note).to_be_visible()
            note.scroll_into_view_if_needed()
            for name in ("查看交付","签收本次交付","演练签收","下载修改前后文件"):
                expect(p.get_by_role("button",name=name,exact=True)).to_have_count(0)
            assert not writes and not blocked and key not in p.locator("body").inner_text()
            assert snapshot(d)==before
            out.mkdir(mode=0o700,parents=True,exist_ok=False)
            p.screenshot(path=out/"waiting.png")
            data=dict(before,width=width,chromium=b.version,posts=writes,outside=len(blocked),
                      note=note.inner_text())
            (out/"waiting.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
            print(before["goal"], width, leases_text(before), "No delivery or approval controls")
        finally:
            b.close()


def leases_text(snapshot):
    return f'{snapshot["settled"]} settled, {snapshot["tokens"]} tokens'


if __name__=="__main__":
    check(Path(sys.argv[1]),int(sys.argv[2]),Path(sys.argv[3]))

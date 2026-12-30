"""Installed UI, synthetic charges in a private directory, original offline ledger readers.

No provider or paid account. Do not run cost_refresh or ccusage here.
"""
from base64 import b64decode
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT=Path(__file__).resolve().parents[1]
NAME="cost-ledger.jsonl"


def _records():
    sys.path.insert(0,str(ROOT/"backend/orca"))
    import cost_amount
    with TemporaryDirectory() as folder:
        root=Path(folder)
        db=root/"test.db"
        with sqlite3.connect(db) as conn:
            conn.execute("CREATE TABLE ledger (model TEXT, cost REAL, ts TEXT, note TEXT)")
            conn.execute("INSERT INTO ledger VALUES ('test',1.5,'','')")
        conn.close()
        when="2026-12-20T01:23:00Z"
        rows=[
            dict(ts=when,who="小林",costUsd=5.25,channel="subscription",model="校对模型",note="NEVER-NOTE"),
            dict(ts=when,who="小青",costUsd=2.25,channel="metered",model="示例模型",taskId="NEVER-TASK"),
            dict(ts=when,who="小林",costUsd=-.25,channel="subscription",model="校对模型"),
            dict(ts=when,costUsd=.5,model="private/path",channel="preset")]
        for agent,n in (("subscription",250),("meter",500),("other",50)):
            rows.append(dict(schema="cost-ledger/v1",countInTotals=True,kind="initial-snapshot",
                source="sessions-live.json",agent=agent,who=agent,model="示例模型",sessionId="NEVER-SESSION",
                tokens=dict(total=n,input=n),sourceCostUsd=.01))
        raw="\n".join(json.dumps(r,ensure_ascii=False) for r in rows)+"\n"
        (root/NAME).write_text(raw)
        rates={k:2 for k in ("input","output","cacheRead","cacheWrite","reasoning")}
        channels=[
            dict(id="monthly",label="套餐甲",billingType="subscription",currency="CNY",
                 match=dict(agents=["subscription"]),monthlyFee=12,allocationPeriodTokens=1000),
            dict(id="meter",label="中转乙",billingType="metered",currency="USD",
                 match=dict(agents=["meter"]),ratesPer1M=rates),
            dict(id="credit",label="积分丙",billingType="credits",currency="USD",
                 match=dict(agents=["points"]),monthlyFee=30,monthlyCreditsAllowance=300)]
        (root/"cost_config.json").write_text(json.dumps(dict(channels=channels)))
        (root/"sessions-live.json").write_text(json.dumps(dict(sessions=[
            dict(agent="points",model="test",tokens=dict(credits=50))])))
        env=dict(PATH=os.defpath,HOME=folder,CONSOLE_DATA_DIR=folder,AGENT_DB=str(db),LANG="C.UTF-8")
        doc=json.loads(subprocess.check_output([sys.executable,"-IB",ROOT/"backend/scripts/cost_by_person.py"],
                                              cwd=root,env=env,timeout=30))
        assert doc["ledgerRows"]==5 and doc["unknownCostUsd"]==2 and doc["byPersonCostUsd"]=={"小林":5,"小青":2.25}
        doc["tokenAccount"]=cost_amount.cost_ledger.summary(root/NAME)
        doc["amountAccount"]=cost_amount.summary(root)
        assert not cost_amount.LAST_RUST_ERROR
        assert doc["amountAccount"]["totalsByCurrencyComputedOnly"]=={"CNY":3,"USD":5.001}
        doc["generatedAt"]=datetime.now(timezone.utc).isoformat()
        print(json.dumps([doc,raw]))


def fundingcheck(ui):
    from playwright.sync_api import expect
    doc,raw=json.loads(subprocess.check_output([sys.executable,"-IB",__file__],cwd=ui.home,timeout=75,
        env=dict(HOME=str(ui.home),TMPDIR=str(ui.home),PATH=os.defpath,LANG="C.UTF-8",
                 CONSOLE_CORE_BIN=str(ROOT/"backend/core-rust/target/release/console-core"))))
    p=ui.p
    assert ui.api("dialogue/snapshots")["mode"]=="none"
    ui.tap("菜单与对话")
    p.get_by_label("搜索工作台").fill("额度与费用")
    p.locator(".drawer-results").get_by_text("额度与费用",exact=True).click()
    area=p.get_by_role("region",name="旧版额度与费用")
    expect(area).to_contain_text("尚未读入",timeout=30000)
    ui.tap("接入旧版快照",area)
    with p.expect_file_chooser() as dialog:
        ui.tap("选择快照文件",area)
    dialog.value.set_files(dict(name="cost-live.json",mimeType="application/json",buffer=json.dumps(doc).encode()))
    group=area.locator("details").filter(has=p.get_by_text("渠道估算",exact=True))
    group.locator("summary").click()
    for text in ("每词元 CNY 0.012","CNY 3","USD 5.001","1 行，50 词元","-800 词元"):
        expect(group).to_contain_text(text)
    group.scroll_into_view_if_needed()
    ui.shot("currencies")
    ui.tap("核对费用明细",area)
    compare=area.get_by_role("region",name="核对费用明细")
    # A second local test line deliberately postdates the exported snapshot.
    if ui.fresh:
        raw+=json.dumps(dict(who="小林",model="示例模型",costUsd=.75,channel="metered"))+"\n"
    with p.expect_file_chooser() as chosen:
        ui.tap("选择旧账明细",compare)
    with p.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/dialogue/funding"),timeout=45000) as reply:
        chosen.value.set_files(dict(name=NAME,mimeType="application/x-ndjson",buffer=raw.encode()))
    assert reply.value.status==200
    payload=reply.value.request.post_data_json
    masked=b64decode(payload["data"],validate=True)
    assert payload["sha256"]==sha256(masked).hexdigest()
    for marker in (b"NEVER-",b"note",b"taskId",b"sessionId",b"private/path",b"sourceCostUsd"):
        assert marker not in masked
    expect(compare).to_contain_text("3 条用量或估算未计入",timeout=30000)
    expect(compare).to_contain_text("其他来源 1 行")
    expect(compare).to_contain_text("快照减明细 USD +1.5")
    expect(compare).to_contain_text("快照减明细 USD -0.75" if ui.fresh else "快照 USD 5，按原口径金额相同")
    compare.get_by_label("按旧账署名查看").select_option(label="小林")
    expect(compare).to_contain_text("第 1 行")
    expect(compare).to_contain_text("第 3 行")
    expect(compare).not_to_contain_text("第 2 行")
    expect(compare).to_contain_text("冲正 USD -0.25")
    expect(compare).to_contain_text("USD 5.75" if ui.fresh else "USD 5")
    assert "NEVER-" not in area.inner_text() and "private/path" not in area.inner_text()
    compare.get_by_text("冲正 USD -0.25",exact=True).scroll_into_view_if_needed()
    ui.shot("attribution")
    ui.tap("移除本次明细",compare)
    expect(compare.get_by_label("按旧账署名查看")).to_have_count(0)
    expect(ui.btn("选择旧账明细",compare)).to_be_enabled(timeout=35000)
    assert len(ui.api("dialogue/snapshots")["files"])==1
    ui.row.update(syntheticLedger=True,actualPaymentsVerified=False,channels=3,excluded=3,
                  redactedBeforeUpload=True,comparison="different" if ui.fresh else "same-person-net")


if __name__=="__main__":
    _records()

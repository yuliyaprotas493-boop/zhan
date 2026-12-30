"""One new synthetic owner's task. No writing to an existing or imported ledger."""
from hashlib import sha256
import json
import re
import time
from playwright.sync_api import expect

QUESTION="读书会有 120 元预算，先买 3 本、再加 1 本，每本 25 元。请列出算式、总支出、结余，说明是否超支。只交付这一份中文核算说明。"


def ownerwork(ui):
    page=ui.p
    area=page.get_by_role("region",name="成员办理",exact=True)
    observed=[]
    def capture(response):
        if not response.url.endswith("/dialogue/goals") or response.status!=200:
            return
        try:
            data=response.json()
        except Exception:
            return
        if "item" in data:
            observed.append(data["item"])
    page.on("response",capture)
    initial=ui.api("dialogue/goals")
    assert initial["liveDispatch"] is False and initial["actionAllowed"] is False
    ui.row.update(isolatedTestOwner=True,explicitAcceptance=False,actions=[])
    def report(r):
        m=r.get("meter",{})
        msg=(r["state"],m.get("phase"),m.get("calls"),m.get("completed"))
        events=ui.row["actions"]
        if not events or tuple(events[-1])!=msg:
            print("phase",msg,flush=True)
            events.append(msg)
    if ui.fresh:
        assert not initial["rows"] and initial["enabled"] is True
        ui.tap("记一件事")
        page.locator("#wish").fill(QUESTION)
        expect(ui.btn("交给成员办理")).to_be_enabled(timeout=18000)
        expect(page.get_by_label("办理内容",exact=True)).to_have_value("budget")
        expect(page.locator("#lg-scope")).to_contain_text("最多 4 次")
        ui.shot("wish")
        assert not ui.api("dialogue/goals")["rows"]
        start=time.monotonic()
        ui.tap("交给成员办理")
        expect(area).to_be_visible(timeout=20000)
        expect(area).to_contain_text(QUESTION,timeout=18000)
        ui.row["ackSeconds"]=round(time.monotonic()-start,3)
        ui.shot("admitted")
        seen=set()
        while time.monotonic()-start<1070:
            if observed:
                r=observed[-1]
                report(r)
                if r["state"]!="running":
                    break
                phase=r["meter"]["phase"]
                if phase not in seen and phase in ("author","review","repair"):
                    seen.add(phase)
                    ui.shot(phase)
            page.wait_for_timeout(1500)
            if area.get_by_role("alert").count():
                break
        ui.row["elapsedSeconds"]=round(time.monotonic()-start,2)
        assert observed
        current=observed[-1]
        ui.row.update(finalState=current["state"],meter=current.get("meter"),decision=current.get("decision"))
        assert current["state"]=="ready" and current["accepted"] is None
        assert current["proof"]["step"]["review"]["reviewer"]=="menxia.1"
        assert current["models"]["author"]!=current["models"]["review"]
        assert current["meter"]["calls"]==current["meter"]["completed"]==2*(1+current["repairs"])<=4
        assert current["meter"]["prompt"]>0 and current["meter"]["completion"]>0
        row,=ui.api("dialogue/goals")["rows"]
        assert "seal" not in row and row["state"]=="ready"
        expect(ui.btn("签收这版成果")).to_be_enabled(timeout=20000)
        ui.shot("delivery")
    else:
        assert len(initial["rows"])==1 and initial["enabled"] is False
        ui.tap("菜单与对话")
        ui.aside.get_by_role("searchbox",name="搜索工作台").fill("旧版目标")
        ui.aside.locator("[data-result]").filter(has_text="旧版目标与独审").first.click()
        expect(area).to_contain_text("本人签收记录已核实",timeout=33000)
        assert observed and observed[-1]["state"]=="accepted"
        report(observed[-1])
        ui.shot("record")
    raw=area.locator("[data-local-output]").inner_text().encode()
    with page.expect_download() as original:
        ui.tap("下载原稿 TXT",area)
    content=original.value.path().read_bytes()
    assert raw==content
    proof=observed[-1]["proof"]
    step=proof["step"]
    assert sha256(content).hexdigest()==step["outputDigest"]==step["review"]["outputDigest"]
    ui.row.update(outputDigest=step["outputDigest"],downloadBytes=len(raw),revision=step["revision"],
                  repairs=step["repairs"],reviewDigest=step["review"]["evidenceDigest"])
    # Sign only this newly created test user's exact, checked arithmetic result.
    output=content.decode()
    assert re.search(r"(?<![0-9])100(?![0-9])",output) and re.search(r"(?<![0-9])20(?![0-9])",output)
    assert not re.search(r"(?<![0-9])30(?![0-9])",output)
    assert re.search(r"(?:没[有]?|不[会]?|未[有]?|无|没有出现)超[出支]|预算[之以]?内",output)
    if ui.fresh:
        assert observed[-1]["text"]==QUESTION
        ui.tap("签收这版成果",area)
        expect(area).to_contain_text("本人签收记录已核实",timeout=35000)
        ui.row["explicitAcceptance"]=True
        report(observed[-1])
        ui.shot("signed")
    assert observed[-1]["proof"].get("ownerVerified") is True and observed[-1]["accepted"]>0
    assert not ui.btn("签收这版成果").count()
    entries=list(ui.home.glob("**/owner-orders/*/ledger/local-usage.jsonl"))
    assert len(entries)==1
    entries=[json.loads(line) for line in entries[0].read_bytes().splitlines()]
    bills=[e for e in entries if e["state"]=="generated"]
    meter=observed[-1]["meter"]
    assert len(entries)==2*len(bills) and len(bills)==meter["calls"]
    assert [b["role"] for b in bills]==["author","review"]*(1+step["repairs"])
    for key in ("prompt","completion"):
        assert meter[key]==sum(b["counts"][key] for b in bills)
    ui.row.update(meter=meter,roles=[b["role"] for b in bills],nativeRechecked=True)
    area.locator("summary").filter(has_text="核对模型").click()
    expect(area).to_contain_text(step["review"]["evidenceDigest"])
    area.locator(".lg-proof").scroll_into_view_if_needed()
    ui.shot("receipt")
    assert not ui.api("dialogue")["rooms"] and not ui.usage()["used"] and not ui.usage()["reserved"]

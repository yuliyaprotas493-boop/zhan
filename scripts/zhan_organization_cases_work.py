"""One new synthetic owner's task. No writing to an existing or imported ledger."""
from hashlib import sha256
import json
import re
import time
from playwright.sync_api import expect

QUESTION="读书会有 120 元预算，先买 3 本、再加 1 本，每本 25 元。请列出算式、总支出、结余，说明是否超支。只交付这一份中文核算说明。"


def verify_lanes(ui,item):
    """Re-read the current native order, never use a mounted or exported replacement."""
    area=ui.p.get_by_role("region",name="本机目标六线复核",exact=True)
    with ui.p.expect_response(lambda r:r.url.endswith("/dialogue/lanes") and r.request.method=="POST" and
                              r.request.post_data_json.get("op")=="review",timeout=34000) as checked:
        ui.tap("核对本单六条工作线",area)
    result=checked.value.json()
    assert checked.value.status==200 and result["liveDispatch"] is result["actionAllowed"] is False
    assert result["mode"]=="order" and result["connected"] and result["phase"]=="waiting_user_acceptance"
    assert result["ownerOrder"]==dict(id=item["id"],snapshot=item["proof"]["snapshot"],
                                      state=item["state"],accepted=item["accepted"])
    expect(area).to_contain_text("本机六线已交回 6 项")
    expect(area).to_contain_text("导出时等待本人验收")
    accepted=item["state"]=="accepted"
    expect(area).to_contain_text("当前本人签收已核实" if accepted else "当前尚未签收")
    lines=area.locator("li[data-lane]")
    expect(lines).to_have_count(6)
    assert [row["key"] for row in result["lanes"]]==["main","research","kernel","stream","console","infra"]
    receipts=[]
    for row in result["lanes"]:
        assert row["attempts"]==1 and row["state"]=="completed" and row["receivedAt"]<=row["finishedAt"]
        assert re.fullmatch("[0-9a-f]{64}",row["receipt"]) and row["report"]["summary"]
        receipts.append(row["receipt"])
    assert len(set(receipts))==6
    area.scroll_into_view_if_needed()
    ui.shot("lanes-"+item["state"])
    texts=dict(input=item["text"],output=item["proof"]["text"])
    assert result["sourceDigests"]=={k:sha256(v.encode()).hexdigest() for k,v in texts.items()}
    total=0
    for i,row in enumerate(result["lanes"]):
        assert row["facts"]["summary"]
        for pos in row["facts"]["marks"]:
            text=texts[pos["source"]]
            assert 0<=pos["start"]<pos["end"]<=len(text)
            assert pos["line"]==text[:pos["start"]].count("\n")+1
            total+=1
    ui.row["locationCount"]=total
    first=lines.nth(0)
    where=result["lanes"][0]["facts"]["marks"][0]
    first.locator("summary").click()
    first.locator("button[data-locate]").first.click()
    expect(first.locator("mark")).to_have_count(1)
    assert first.locator("mark").text_content()==texts[where["source"]][where["start"]:where["end"]]
    first.locator("mark").scroll_into_view_if_needed()
    ui.shot("locate-"+item["state"])
    lines.nth(2).locator("summary").click()
    expect(lines.nth(2)).to_contain_text(receipts[2])
    key="orderReceipts" if not item.get("origin") else "followupReceipts"
    if key in ui.row:
        assert ui.row[key]==receipts
    ui.row[key]=receipts
    ui.row.setdefault("verifiedStates",[]).append(item["state"])


def firstwork(ui):
    page=ui.p
    def shortcut(term,title):
        if not ui.aside.get_by_role("searchbox",name="搜索工作台").is_visible():
            ui.tap("菜单与对话")
        ui.aside.get_by_role("searchbox",name="搜索工作台").fill(term)
        option=ui.aside.locator("[data-result]").filter(has_text=title)
        expect(option).to_have_count(1)
        option.click()
        ui.row.setdefault("found",[]).append(term)
    assert not ui.api("dialogue/goals")["enabled"]
    shortcut("常驻七席" if ui.fresh else "常驻","常驻职能")
    expect(page.locator(".org-home .org-contact")).to_have_count(7)
    ui.shot("seats")
    ui.tap("个人决策大脑的档案")
    expect(ui.aside).to_contain_text("实际承办 BOT")
    assert not ui.aside.locator(".lg-member").count()
    ui.shot("founder")
    ui.tap("返回成员名册",ui.aside)
    ui.aside.locator(".member-line").filter(has_text=re.compile("^户部")).first.click()
    ui.aside.locator("summary").filter(has_text="办理与独审记录").click()
    expect(ui.aside).to_contain_text("这位成员还没有本机文字任务")
    ui.shot("empty-bot")
    ui.tap("返回成员名册",ui.aside)
    ui.tap("返回工作台菜单",ui.aside)
    shortcut("工作记录","成员办理记录")
    area=page.get_by_role("region",name="成员办理",exact=True)
    expect(area).to_contain_text("还没有本机任务")
    ui.shot("record")
    ui.tap("交办一件事",area)
    page.locator("#wish").fill("帮我规划周末的读书会")
    expect(page.locator(".lg-setup")).to_have_js_property("open",True)
    expect(page.get_by_label("你想办成什么？",exact=True)).to_be_visible()
    expect(page.locator(".lg-setup")).to_contain_text("--chat-alternate")
    expect(page.locator(".lg-setup")).to_contain_text("还没有接入本机模型")
    assert not ui.btn("交给成员办理").count()
    ui.shot("preparation")
    ui.tap("取消",page.locator(".wish-form"))
    shortcut("交办","交办一件事")
    expect(page.locator("#wish")).to_have_value("帮我规划周末的读书会")
    ui.shot("draft")
    assert not ui.api("dialogue/goals")["rows"] and not ui.api("dialogue")["rooms"]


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
        ui.aside.get_by_role("searchbox",name="搜索工作台").fill("工作记录")
        ui.aside.locator("[data-result]").filter(has_text="成员办理记录").first.click()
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
        verify_lanes(ui,observed[-1])
        if ui.review_at_acceptance:
            offer=current["learnOffer"]
            assert offer["role"]=="xingbu" and offer["maxCalls"]==1 and offer["model"]!=current["models"]["author"]
            expect(area).to_contain_text(offer["text"])
            expect(area).to_contain_text("仅签收不会触发")
            ui.btn("签收并交刑部独审写法",area).scroll_into_view_if_needed()
            ui.shot("offer")
            with page.expect_response(lambda r:r.url.endswith("/dialogue/goals") and r.request.method=="POST"
                    and r.request.post_data_json.get("op")=="accept",timeout=49000) as combined:
                ui.tap("签收并交刑部独审写法",area)
            posted=combined.value.request.post_data_json
            assert posted==dict(op="accept",requestId=current["id"],seal=current["seal"],
                                after=dict(op="learn",seal=offer["seal"],maxCalls=1))
            assert combined.value.status==200
            signed=combined.value.json()["item"]
            assert signed["proof"]["ownerVerified"] and signed["method"]["learning"]["state"]=="running"
            assert signed["method"]["text"]==offer["text"] and not signed["method"]["preferred"]
            ui.row.update(reviewAtAcceptance=True,optionalGrantCalls=1)
        else:
            ui.tap("签收这版成果",area)
        expect(area).to_contain_text("本人签收记录已核实",timeout=35000)
        ui.row["explicitAcceptance"]=True
        report(observed[-1])
        ui.shot("signed")
    assert observed[-1]["proof"].get("ownerVerified") is True and observed[-1]["accepted"]>0
    assert not ui.btn("签收这版成果").count()
    verify_lanes(ui,observed[-1])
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
    area.locator(".lg-proof").filter(has_text="核对模型、用量与记录").first.scroll_into_view_if_needed()
    ui.shot("receipt")
    assert not ui.api("dialogue")["rooms"] and not ui.usage()["used"] and not ui.usage()["reserved"]

NEXT_QUESTION="手工课有 260 元预算，买 6 套工具，每套 30 元。请列出算式、总支出、结余，说明是否超支。只交付一份中文核算说明。"


def evolve(ui):
    ownerlearn(ui,independent=True)


def _review_result(ui,area,observed,order,pending):
    """One isolated order. A missing progress marker is not a terminal receipt."""
    limit=time.monotonic()+880
    alert=area.locator(':scope > p[role="alert"]')
    terminal=area.locator('[data-method-review]:not([data-method-review="running"])')
    for attempt in range(2):
        remaining=int((limit-time.monotonic())*1000)
        assert remaining>0,"experience review deadline"
        expect(terminal.or_(alert)).to_be_visible(timeout=remaining)
        if not alert.count():
            item=observed[-1]
            assert item["id"]==order["id"] and item["state"]=="accepted"
            assert item["proof"]["ownerVerified"] and item["proof"]["snapshot"]==order["proof"]["snapshot"]
            method=item["method"]
            review=method["learning"]
            assert method["proposalId"]==pending["proposalId"]==review["proposal"]
            assert review["source"]==order["proof"]["snapshot"]
            for key in ("serial","trigger","reviewer","model"):
                assert review[key]==pending["learning"][key]
            assert review["state"] in ("applied","interrupted","rejected")
            assert terminal.get_attribute("data-method-review")==review["state"]
            return review
        assert not attempt,"experience review detail still unavailable"
        ui.row["reviewReadRefreshes"]=1
        ui.tap("刷新进度",area)
        expect(alert).to_have_count(0,timeout=12000)
    raise AssertionError("experience review missing")


def ownerlearn(ui,*,independent=False):
    """Only task one is signed. Optional independent learning must use an actual model response."""
    page=ui.p
    observed=[]
    def details(response):
        if response.url.endswith("/dialogue/goals") and response.status!=200:
            ui.row.setdefault("goalHttpErrors",[]).append(response.status)
        if response.url.endswith("/dialogue/goals") and response.status==200:
            try:
                item=response.json().get("item")
                if item:
                    observed.append(item)
            except Exception:
                return
    page.on("response",details)
    if ui.fresh:
        ownerwork(ui)
        area=page.get_by_role("region",name="成员办理",exact=True)
        if not ui.review_at_acceptance:
            expect(area).to_contain_text("尚未经过经验独审")
        one=observed[-1]
        guide=one["method"]
        assert one["state"]=="accepted" and guide["formal"] is False
        assert guide["author"]==one["team"]["author"]["id"]!=one["team"]["review"]["id"]
        assert guide["selected"]==guide["accepted"]==0 and guide["withdrawn"] is None
        assert not re.search("读书会|120|25|元预算|总支出：",guide["text"])
        ui.btn("用这个写法再办一件",area).scroll_into_view_if_needed()
        ui.shot("personal-method")
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from zipfile import ZipFile
        import subprocess
        import sys
        disclosure=area.locator("summary").filter(has_text="准备给独审的经验候选")
        disclosure.click()
        with page.expect_download(timeout=30000) as result:
            ui.tap("下载候选材料 ZIP",area)
        downloaded=result.value.path()
        with ZipFile(downloaded) as archive, TemporaryDirectory() as tmp:
            root=Path(tmp)/"proposal"
            root.mkdir()
            store=Path(tmp)/"store"
            name="source-"+one["proof"]["snapshot"]+".json"
            assert sorted(archive.namelist())==["candidate.json",name]
            for member in ("candidate.json",name):
                data=archive.read(member)
                assert guide["seal"].encode() not in data and QUESTION.encode() not in data
                (root/member).write_bytes(data)
            doc=json.loads(archive.read("candidate.json"))
            origin=json.loads(archive.read(name))
            assert doc["lesson"]==guide["text"] and doc["trigger"]=="task_done"
            assert origin["formal"] is False and origin["delivery"]==one["proof"]["snapshot"]
            assert origin["sourceOutput"]==one["proof"]["step"]["outputDigest"]
            tool=Path(__file__).resolve().with_name("learning_loop.py")
            args=[sys.executable,"-IB",str(tool),"--store",str(store),"--repo-root",str(root),
                  "propose","--json-file","candidate.json"]
            first,again=[json.loads(subprocess.check_output(args,cwd=root)) for _ in range(2)]
            assert first["status"]=="pending_review" and again["duplicate"] is True
            row,=(store/"candidates.jsonl").read_text().splitlines()
            row=json.loads(row)
            assert row["status"]=="pending_review" and row["review"] is row["applied"] is None
            ui.row["pendingCandidate"]=True
            ui.row["proposalDigest"]=sha256(downloaded.read_bytes()).hexdigest()
        if independent:
            disclosure.click()
            if ui.review_at_acceptance:
                pending=next(it["method"] for it in observed if it.get("method",{}).get("learning",{}).get("state")=="running")
            else:
                assert not guide["preferred"] and not ui.api("dialogue/goals").get("preferences")
                with page.expect_response(lambda r:r.url.endswith("/dialogue/goals") and r.request.method=="POST"
                    and r.request.post_data_json.get("op")=="learn",timeout=30000) as submitted:
                    ui.tap("交刑部独审，核实后记住",area)
                assert submitted.value.status==200
                pending=submitted.value.json()["item"]["method"]
            assert pending["learning"]["state"]=="running" and pending["proposalId"]==first["id"]
            assert not pending["preferred"] and not pending.get("learnSeal")
            ui.row["nativeRegistration"]=pending["proposalId"]
            if not ui.review_at_acceptance:
                expect(area).to_contain_text("刑部正在独审")
            ui.shot("independent")
            review=_review_result(ui,area,observed,one,pending)
            assert review["state"]=="applied",review["state"]
            assert review["role"]=="xingbu" and review["reviewer"] not in [x["id"] for x in one["team"].values()]
            assert review["quote"] in one["proof"]["text"] and review["source"]==one["proof"]["snapshot"]
            assert review["model"]!=one["models"]["author"] and review["sameFamily"] and review["maxCalls"]==1
            assert review["prompt"]>0 and review["completion"]>0 and review["adopted"] and not review["assessments"]
            assert ui.api("dialogue/goals")["preferences"]=={"budget":one["id"]}
            expect(area).to_contain_text("已设为核算预算的常用写法",timeout=22000)
            expected_trigger="atAcceptance" if ui.review_at_acceptance else "afterAcceptance"
            assert pending["learning"]["trigger"]==review["trigger"]==expected_trigger
            ui.row["reviewTrigger"]=expected_trigger
            area.locator("summary").filter(has_text="查看经验独审依据").click()
            expect(area).to_contain_text("签收时同时交审" if ui.review_at_acceptance else "签收后另行交审")
            with page.expect_download() as copied:
                ui.tap("下载本条专业记忆",area)
            memory=copied.value.path().read_bytes()
            assert memory.decode()==review["memory"] and guide["text"] in review["memory"]
            assert first["id"] in review["memory"] and "刑部" not in review["memory"].split("教训：",1)[-1].splitlines()[0]
            assert QUESTION not in review["memory"] and one["proof"]["text"] not in review["memory"]
            ui.row["learning"]={k:v for k,v in review.items() if k not in ("memory","quote","reviewer")}
            ui.row["memorySha256"]=sha256(memory).hexdigest()
            area.locator("[data-method-review]").scroll_into_view_if_needed()
            ui.shot("approved-method")
        else:
            with page.expect_response(lambda r:r.url.endswith("/dialogue/goals") and r.request.method=="POST"
                and r.request.post_data_json.get("op")=="propose",timeout=30000) as pending:
                ui.tap("在本机登记待独审",area)
            assert pending.value.status==200
            entry=pending.value.json()["item"]["method"]
            assert entry["proposalId"]==first["id"] and entry["formal"] is False
            ui.row["nativeRegistration"]=entry["proposalId"]
            expect(area).to_contain_text("本机已登记，待独审")
            ui.shot("candidate")
            disclosure.click()
            assert not guide["preferred"] and not ui.api("dialogue/goals").get("preferences")
            ui.tap("设为同类任务的常用写法",area)
            expect(area).to_contain_text("已设为核算预算的常用写法",timeout=22000)
            assert ui.api("dialogue/goals")["preferences"]=={"budget":one["id"]}
            assert observed[-1]["method"]["proposalId"]==entry["proposalId"]
            ui.shot("preferred")
            ui.tap("取消常用",area)
            expect(ui.btn("设为同类任务的常用写法",area)).to_be_visible(timeout=22000)
            assert not ui.api("dialogue/goals")["preferences"]
            ui.tap("设为同类任务的常用写法",area)
            expect(ui.btn("取消常用",area)).to_be_visible(timeout=22000)
        ui.tap("用这个写法再办一件",area)
        expect(page.locator("#wish")).to_have_value("")
        expect(page.locator(".lg-assign")).to_contain_text(guide["text"])
        ui.tap("取消",page.locator(".wish-form"))
        ui.tap("记一件事")
        page.locator("#wish").fill(NEXT_QUESTION)
        options=page.locator(".lg-assign")
        expect(options).to_contain_text("按你的常用写法",timeout=24000)
        expect(options).to_contain_text(guide["text"])
        ui.tap("本次不用",options)
        expect(options).not_to_contain_text(guide["text"])
        ui.shot("skip-once")
        ui.tap("取消",page.locator(".wish-form"))
        ui.tap("记一件事")
        expect(page.locator("#wish")).to_have_value(NEXT_QUESTION)
        expect(options).to_contain_text("按你的常用写法",timeout=24000)
        assert len(ui.api("dialogue/goals")["rows"])==1
        ui.row.update(preferenceExplicit=not independent,clearedAndReselected=not independent,skippedOnce=True,autoStarted=False)
        expect(page.get_by_label("办理内容",exact=True)).to_have_value("budget")
        expect(ui.btn("交给成员办理")).to_be_enabled(timeout=18000)
        ui.shot("new-brief")
        start=time.monotonic()
        ui.tap("交给成员办理")
        expect(area).to_contain_text(NEXT_QUESTION,timeout=30000)
        ui.row["nextAckSeconds"]=round(time.monotonic()-start,3)
        seen=[]
        while time.monotonic()-start<1110:
            active=observed[-1]
            if active["id"]!=one["id"]:
                assert active["origin"]==one["id"] and active["team"]==one["team"]
                status=(active["state"],active["meter"]["phase"])
                if not seen or seen[-1]!=status:
                    print("second",status,flush=True)
                    seen.append(status)
                if active["state"]!="running":
                    break
            if area.get_by_role("alert").count():
                break
            page.wait_for_timeout(1200)
        ui.row.update(nextPhases=seen,nextElapsedSeconds=round(time.monotonic()-start,2))
        assert active["state"]=="ready" and active["accepted"] is None and not active.get("method")
        assert active["proof"]["step"]["review"]["reviewer"]=="menxia.1" and active["meter"]["calls"] in (2,4)
        expect(ui.btn("签收这版成果",area)).to_be_enabled(timeout=20000)
        body=active["proof"]["text"]
        assert all(re.search(r"(?<![0-9])"+n+r"(?![0-9])",body) for n in ("180","80"))
        assert "超支" in body or "预算内" in body
        with page.expect_download() as download:
            ui.tap("下载原稿 TXT",area)
        copy=download.value.path().read_bytes()
        assert copy==body.encode()
        checksum=sha256(copy).hexdigest()
        assert checksum==active["proof"]["step"]["outputDigest"]==active["proof"]["step"]["review"]["outputDigest"]
        contract,=ui.home.glob("**/owner-orders/"+active["id"]+"/contract.json")
        admitted=json.loads(contract.read_bytes())
        assert admitted["originalInput"]==NEXT_QUESTION and guide["text"] in admitted["steps"][0]["instruction"]
        assert not re.search("读书会|120|25",admitted["steps"][0]["instruction"]+admitted["originalInput"])
        ui.row.update(secondDigest=checksum,sourceLinked=True,formal=False,priorTextInBrief=False,
                      secondMeter=active["meter"],secondAccepted=False,secondRepairs=active["repairs"])
        ui.shot("second-result")
        verify_lanes(ui,active)
        assert active["formatMatched"] is True
        source=area.locator("details.lg-proof").filter(has_text="这次沿用的写法与来源")
        source.locator("summary").click()
        expect(source).to_contain_text("可识别出同一种格式",timeout=30000)
        expect(source).to_contain_text(one["proof"]["step"]["outputDigest"])
        with page.expect_download() as prior:
            ui.tap("下载来源原稿 TXT",source)
        assert sha256(prior.value.path().read_bytes()).hexdigest()==one["proof"]["step"]["outputDigest"]
        ui.row.update(sourceDownloaded=True,sourceFormatMatched=True)
        source.scroll_into_view_if_needed()
        ui.shot("compare")
        if independent:
            # Temporarily disconnect only this test's newly-created original.
            # A missing attachment must not trap an owner in an old default.
            folder,=ui.home.glob("**/owner-orders/"+one["id"])
            parked=folder.with_name("disconnected-"+one["id"])
            assert folder.is_dir() and not parked.exists()
            folder.rename(parked)
            try:
                area.locator(".lg-row").filter(has_text="已签收").click()
                expect(ui.btn("撤回这份任务的写法",area)).to_be_visible(timeout=30000)
                expect(ui.btn("用这个写法再办一件",area)).to_have_count(0)
                area.locator("summary").filter(has_text="管理常用写法").click()
                with page.expect_response(lambda r:r.url.endswith("/dialogue/goals") and r.request.method=="POST"
                                          and r.request.post_data_json.get("op")=="resetDefault") as default:
                    ui.tap("取消核算预算的常用写法",area)
                assert default.value.status==200 and not default.value.json()["preferences"]
                expect(area).to_contain_text("已取消核算预算的常用写法")
                assert len(ui.api("dialogue/goals")["rows"])==2
                ui.row.update(defaultRemovedWithoutOriginal=True)
                area.locator("[role=status]").filter(has_text="已取消核算预算").scroll_into_view_if_needed()
                ui.shot("default-cleared")
            finally:
                parked.rename(folder)
        else:
            # The private default can be disabled from a new, unsubmitted draft.
            # No new review or replay of the prior acceptance is needed here.
            ui.tap("记一件事")
            page.locator("#wish").fill("再核算一笔预算")
            expect(options).to_contain_text("按你的常用写法",timeout=24000)
            with page.expect_response(lambda r:r.url.endswith("/dialogue/goals") and r.request.method=="POST" and
                                      r.request.post_data_json.get("op")=="resetDefault") as default:
                ui.tap("取消常用",options)
            assert default.value.status==200 and not default.value.json()["preferences"]
            expect(options).not_to_contain_text("按你的常用写法")
            assert len(ui.api("dialogue/goals")["rows"])==2
            ui.row.update(defaultRemovedInDraft=True)
            ui.shot("default-cleared")
            ui.tap("清空",page.locator(".wish-form"))
            ui.tap("取消",page.locator(".wish-form"))
        area.locator(".lg-row").filter(has_text="已签收").click()
        expect(area).to_contain_text("你已选用 1 次，其中 0 件已签收",timeout=30000)
        if independent:
            report=observed[-1]["method"]["learning"]
            assert report["assessments"]==[dict(state="ready",source=active["proof"]["snapshot"],matched=True,via="default")]
            expect(area).to_contain_text("1 份格式相符，其中 0 份已签收")
            area.locator("[data-method-review]").scroll_into_view_if_needed()
            ui.shot("effect")
            ui.row["recheckedUse"]=report["assessments"]
            (ui.home/"method-recheck.json").write_text(json.dumps(
                dict(uses=report["assessments"],evidence=report["evidence"])))
            return
        ui.tap("撤回这条写法",area)
        expect(area).to_contain_text("已撤回的个人写法",timeout=30000)
        assert observed[-1]["method"]["withdrawn"]>0 and "seal" not in observed[-1]["method"]
        assert "proposalSeal" not in observed[-1]["method"] and not ui.btn("在本机登记待独审").count()
        assert not ui.api("dialogue/goals")["preferences"]
        assert not ui.btn("用这个写法再办一件").count()
        ui.shot("withdrawn")
    else:
        rows=ui.api("dialogue/goals")
        second,first=rows["rows"]
        assert not rows["preferences"]
        assert not rows["enabled"] and second["origin"]==first["id"] and first["team"]==second["team"]
        assert [second["state"],first["state"]]==["ready","accepted"]
        ui.row.update(secondAccepted=False,profiles=[],modelDisconnected=True)
        if independent:
            ui.tap("BOT")
            ui.tap("户部的档案")
            ui.aside.locator("summary").filter(has_text="办理与独审记录").click()
            area=ui.aside.get_by_role("region",name="成员办理",exact=True)
            expect(area.locator(".lg-row")).to_have_count(2,timeout=30000)
            area.locator(".lg-row").filter(has_text="已签收").click()
            expect(area).to_contain_text("本机专业记忆 1 条",timeout=30000)
            expect(area).to_contain_text("刑部独审通过",timeout=30000)
            proof=observed[-1]["method"]["learning"]
            baseline=json.loads((ui.home/"method-recheck.json").read_text())
            assert proof["assessments"]==baseline["uses"] and proof["evidence"]==baseline["evidence"]
            ui.row.update(verifiedOnMember=True,reviewDigest=proof["evidence"])
            area.locator("[data-method-review]").scroll_into_view_if_needed()
            ui.shot("member-memory")
            ui.tap("撤回这条写法",area)
            expect(area).to_contain_text("已撤回的个人写法",timeout=30000)
            assert not ui.btn("用这个写法再办一件").count()
            assert not area.locator("[data-method-review]").count() and not ui.api("dialogue/goals")["preferences"]
            expect(area).not_to_contain_text("本机专业记忆 1 条")
            ui.row["withdrawn"]=True
            ui.shot("withdrawal-verified")
            return
        ui.tap("BOT")
        for role,label,prefix in (("author","负责起草与返工","户部"),("review","负责独立审查","门下")):
            if role=="author":
                ui.tap("户部的档案")
            else:
                ui.aside.locator(".member-line").filter(has_text=re.compile("^门下")).first.click()
            ui.aside.locator("summary").filter(has_text="办理与独审记录").click()
            area=ui.aside.get_by_role("region",name="成员办理",exact=True)
            expect(area).to_contain_text(label,timeout=24000)
            expect(area.locator(".lg-row")).to_have_count(2)
            expect(area).to_contain_text(NEXT_QUESTION)
            expect(area).to_contain_text("本人用量")
            area.locator(".lg-body").scroll_into_view_if_needed()
            ui.shot("profile-"+role)
            source=area.locator("details.lg-proof").filter(has_text="这次沿用的写法与来源")
            source.locator("summary").click()
            expect(source).to_contain_text("已撤回，不再提供给新任务",timeout=30000)
            expect(source).to_contain_text("同一种格式")
            source.scroll_into_view_if_needed()
            ui.shot("compare-"+role)
            area.locator(".lg-row").filter(has_text="已签收").click()
            expect(area).to_contain_text("已撤回的个人写法",timeout=30000)
            expect(area).to_contain_text("本人签收记录已核实")
            assert observed[-1]["method"]["withdrawn"]>0
            assert not ui.btn("用这个写法再办一件").count()
            ui.row["profiles"].append(dict(role=role,orders=2,withdrawn=True))
            if role=="author":
                ui.tap("返回成员名册",ui.aside)
        ui.shot("withdrawal-verified")
    assert not ui.api("dialogue")["rooms"] and not ui.usage()["used"] and not ui.usage()["reserved"]

BRIEF="给邻居写一则读书会通知。周六下午三点在社区阅览室举行，提醒每人带一本旧书。60 字以内，直接给出中文通知，不要附加说明。"


def ownercontrol(ui):
    """Start, interrupt and inspect a genuinely admitted task, then commission a different one."""
    page=ui.p
    area=page.get_by_role("region",name="成员办理",exact=True)
    seen=[]
    def capture(response):
        if not response.url.endswith("/dialogue/goals") or response.status!=200:
            return
        try:
            body=response.json()
            if "item" in body:
                seen.append(body["item"])
        except Exception:
            pass
    page.on("response",capture)
    status=ui.api("dialogue/goals")
    if ui.fresh:
        assert status["enabled"] and not status["rows"]
        ui.tap("BOT")
        ui.tap("户部的档案")
        ui.aside.locator("summary").filter(has_text="办理与独审记录").click()
        expect(ui.btn("请户部办理 · 核算预算",ui.aside)).to_be_enabled(timeout=18000)
        ui.shot("profile-start")
        ui.tap("请户部办理 · 核算预算",ui.aside)
        page.locator("#wish").fill("请核算这份预算，列三步。预算 45 元，借书 8 元，复印 12 元。")
        expect(page.locator(".lg-assign")).to_contain_text("已点名 · 户部")
        expect(page.get_by_label("办理内容",exact=True)).to_have_value("budget")
        expect(page.get_by_label("办理内容",exact=True)).to_be_disabled()
        ui.shot("named")
        with page.expect_response(lambda r:r.url.endswith("/dialogue/goals") and r.request.method=="POST" and
                                  r.request.post_data_json.get("op")=="start",timeout=30000) as start:
            ui.tap("交给成员办理")
        author=start.value.json()["item"]["team"]["author"]
        assert author["id"]==start.value.request.post_data_json["assignedTo"] and author["name"]=="户部"
        ui.row["namedAuthor"]=author["name"]
        expect(area).to_contain_text("核算预算",timeout=25000)
        expect(area).to_contain_text("已登记 1 / 4",timeout=90000)
        ui.shot("before-stop")
        ui.tap("停止办理",area)
        expect(area).to_contain_text("已停止",timeout=50000)
        expect(area).to_contain_text("完整用量待核")
        assert seen[-1]["state"]=="stopped" and not seen[-1].get("seal") and not seen[-1].get("proof")
        assert not ui.btn("签收这版成果").count() and not ui.btn("停止办理").count()
        ui.row["interruptedMeter"]=seen[-1]["meter"]
        ui.shot("stopped")
        ui.tap("记一件事")
        page.locator("#wish").fill(BRIEF)
        expect(page.get_by_label("办理内容",exact=True)).to_have_value("document",timeout=15000)
        ui.shot("document")
        started=time.monotonic()
        ui.tap("交给成员办理")
        expect(area).to_contain_text(BRIEF,timeout=25000)
        steps=[]
        while time.monotonic()-started<1100:
            current=seen[-1]
            if current["text"]==BRIEF:
                pair=(current["state"],current["meter"]["phase"])
                if not steps or steps[-1]!=pair:
                    steps.append(pair)
                    print("document",pair,flush=True)
                if current["state"]!="running":
                    break
            page.wait_for_timeout(1200)
        ui.row.update(seconds=round(time.monotonic()-started,2),phases=steps)
    else:
        assert not status["enabled"] and [r["state"] for r in status["rows"]]==["ready","stopped"]
        ui.tap("菜单与对话")
        ui.aside.get_by_role("searchbox",name="搜索工作台").fill("工作记录")
        with page.expect_response(lambda r:r.url.endswith("/dialogue/goals") and r.request.method=="POST" and
                                  r.request.post_data_json.get("op")=="read") as loaded:
            ui.aside.locator("[data-result]").filter(has_text="成员办理记录").first.click()
        expect(area).to_contain_text(BRIEF,timeout=25000)
        current=loaded.value.json()["item"]
    expect(ui.btn("签收这版成果",area)).to_be_enabled(timeout=20000)
    assert current["state"]=="ready" and current["accepted"] is None and current["kind"]=="document"
    step=current["proof"]["step"]
    assert step["seat"]=="li_ritual.1" and step["review"]["reviewer"]=="menxia.1"
    assert step["review"]["decision"]=="approve" and current["meter"]["completed"]==2*(step["repairs"]+1)
    output=current["proof"]["text"]
    assert len(output.strip())<=60 and all(word in output for word in ("读书","社区阅览室","旧书"))
    assert re.search(r"周六|星期六|礼拜六",output) and re.search(r"(?:下午[三3]|15[:：点时])",output)
    with page.expect_download() as notice:
        ui.tap("下载原稿 TXT",area)
    assert notice.value.path().read_bytes()==output.encode()
    assert sha256(output.encode()).hexdigest()==step["review"]["outputDigest"]==step["outputDigest"]
    assert [r["state"] for r in ui.api("dialogue/goals")["rows"]]==["ready","stopped"]
    ui.row.update(documentBytes=len(output.encode()),characters=len(output),meter=current["meter"],
                  documentDigest=step["outputDigest"],accepted=False)
    ui.shot("notice")
    verify_lanes(ui,current)
    if not ui.fresh:
        with page.expect_response(lambda r:r.url.endswith("/dialogue/goals") and r.request.method=="POST" and
                                  r.request.post_data_json.get("op")=="read") as stopped:
            area.locator(".lg-row").filter(has_text="已停止").click()
        expect(area).to_contain_text("完整用量待核")
        last=stopped.value.json()["item"]
        assert last["state"]=="stopped" and not last.get("seal")
        assert last["meter"]["calls"]==1 and not ui.btn("停止办理").count()
        ui.shot("after-restart")
    assert not ui.usage()["used"] and not ui.usage()["reserved"]

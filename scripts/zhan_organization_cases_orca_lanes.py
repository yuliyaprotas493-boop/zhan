"""Check the six local channel receipts against either unedited books export."""
from base64 import b64decode
from hashlib import sha256
import json

_FIRST="e9526ab7cb8a4f2993611cccca2127b312c90505cb4486133156988190ae997e"
_REPAIRED="baa35729431c2105f67495f2999b9c45a2bedbd1f39069e6ca8f49b0ab24eb4a"
_LINES=["main","research","kernel","stream","console","infra"]


def _digest(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()


def _verify(folder, result, original):
    """Primary channel receipt, native claim event and visible content must all agree."""
    primary=json.loads((folder/"channel-tasks.json").read_bytes())
    mirror=json.loads((folder/"task-state.json").read_bytes())
    assert sorted(primary["channels"])==sorted(_LINES)
    assert len(primary["tasks"])==len(mirror["tasks"])==len(_LINES)
    for row in result["lanes"]:
        key,task=row["key"],row["task"]
        assert row["attempts"]==1 and row["state"]=="completed" and row["receivedAt"]<=row["finishedAt"]
        channel,claim=primary["tasks"][task],mirror["tasks"][task]
        assert channel["owner"]==key==channel["channel_id"]==primary["channels"][key]["lead"]
        assert channel["revision"]==row["revision"] and channel["state"]==claim["state"]=="completed"
        assert channel["result"]==claim["result"] and not claim["lease_token"] and claim["attempts"]==1
        received,=[e for e in claim["history"] if e["kind"]=="state:active"]
        assert received["detail"]=="claimed by local-review-"+key
        assert int(received["at"]*1000)==row["receivedAt"]
        receipt=channel["result"]
        assert receipt["snapshot"]==result["snapshot"]==folder.name
        assert receipt["claimRevision"]+1==row["revision"]
        assert receipt["reportDigest"]==_digest(row["report"]) and _digest(receipt)==row["receipt"]
    for data in (primary,mirror,result):
        text=json.dumps(data,ensure_ascii=False)
        assert original.decode() not in text and str(folder) not in text
    assert "lease_token" not in str(result) and "base64" not in str(result)


def orcalanes(ui):
    from playwright.sync_api import expect
    path=ui.export/"orca-evidence.json"
    raw=path.read_bytes()
    pin=sha256(raw).hexdigest()
    assert pin in (_FIRST,_REPAIRED)
    repaired=pin==_REPAIRED
    doc=json.loads(raw)
    step,=doc["steps"]
    file,=doc["files"]
    original=b64decode(file["base64"],validate=True)
    assert step["state"]=="accepted" and step["review"]["method"]=="model" and step["review"]["decision"]=="approve"
    assert sha256(original).hexdigest()==step["review"]["outputDigest"]==file["sha256"]
    assert step["revision"]==file["revision"]==(12 if repaired else 7)
    assert doc["phase"]=="waiting_user_acceptance"
    folder=ui.home/"data/zhan/personal/desk/private/orca-lanes"/pin
    if ui.fresh:
        assert not folder.exists()
    p=ui.p
    ui.tap("菜单与对话")
    p.get_by_label("搜索工作台").fill("频道任务")
    p.locator(".drawer-results").get_by_text("频道任务",exact=True).click()
    desk=p.get_by_role("region",name="频道记录")
    area=desk.locator(".orca-lanes")
    title=area.locator(":scope > summary")
    expect(title).to_contain_text("Orca 六线复核")
    def action(op,label=None):
        with p.expect_response(lambda r:r.url.endswith("/dialogue/lanes") and r.request.method=="POST") as response:
            if label:
                ui.tap(label,area)
            else:
                title.click()
        sent=response.value.request.post_data_json
        if not ui.pin:
            copy=sent.pop("selected")
            assert copy["name"]==path.name and copy["size"]==len(raw) and copy["snapshot"]==pin
            assert b64decode(copy["data"],validate=True)==raw and set(copy)=={"name","size","snapshot","data"}
        assert sent["op"]==op and set(sent)==({"op"} if op=="inspect" else
            {"op","seal","lane"} if op=="run" else {"op","seal"})
        body=response.value.json()
        assert response.value.ok and body["snapshot"]==pin and body["mode"]==("mounted" if ui.pin else "copy")
        assert body["liveDispatch"] is False and body["actionAllowed"] is False
        assert [r["key"] for r in body["lanes"]]==_LINES
        expect(area).to_contain_text(pin)
        expect(area.locator("[data-lane]")).to_have_count(6)
        return body

    def choose(wrong):
        with p.expect_file_chooser() as chosen:
            ui.tap("选择复核原件",area)
        chosen.value.set_files(dict(name=path.name,mimeType="application/json",buffer=raw))
        expect(area).to_contain_text("已选 orca-evidence.json")
        digest=area.get_by_label("导出时的 SHA-256")
        if wrong:
            before=ui.row["posts"].count("dialogue/lanes")
            digest.fill("0"*64)
            ui.tap("核对六线原件",area)
            expect(area.get_by_role("alert")).to_contain_text("与导出摘要不一致")
            expect(area.locator("[data-lane]")).to_have_count(0)
            assert ui.row["posts"].count("dialogue/lanes")==before
            area.evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})")
            ui.shot("wrong-pin")
        digest.fill(pin)
        return action("inspect","核对六线原件")

    if ui.pin:
        assert ui.pin==pin
        initial=action("inspect")
    else:
        with p.expect_response(lambda r:r.url.endswith("/dialogue/lanes") and r.request.method=="POST") as empty:
            title.click()
        assert empty.value.ok and empty.value.request.post_data_json=={"op":"inspect"}
        assert empty.value.json()["connected"] is False
        expect(area.locator("[data-lane]")).to_have_count(0)
        initial=choose(True)
        ui.row.update(manual=True,rejectedBeforeUpload=True)

    kernel=area.locator('[data-lane="kernel"]')
    if ui.fresh:
        assert not folder.exists() and all(r["state"]=="new" for r in initial["lanes"])
        queued=action("queue","委托六线复核")
        assert all(r["state"]=="queued" and not r["attempts"] for r in queued["lanes"])
        first=action("run","只办内核")
        assert [r["attempts"] for r in first["lanes"]]==[0,0,1,0,0,0]
        paused=action("pause","暂停未办任务")
        assert [r["state"] for r in paused["lanes"]]==["paused","paused","completed","paused","paused","paused"]
        expect(area).to_contain_text("已暂停 5 项")
        kernel.evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})")
        ui.shot("paused")
        resumed=action("resume","恢复排队")
        assert sum(r["state"]=="queued" for r in resumed["lanes"])==5
        result=action("runAll","办理排队任务")
        assert first["lanes"][2]==result["lanes"][2]
    else:
        result=initial
    _verify(folder,result,original)
    expect(area).to_contain_text("六线已领取 6 项，已交回 6 项，排队 0 项")
    expect(area).to_contain_text("原目标等待本人验收")
    expect(area).to_contain_text("模型审核通过 1 项")
    expect(area).to_contain_text("已核对 1 份附件，共 97 字节")
    for label in ("委托六线复核","办理排队任务","恢复排队","暂停未办任务","批准","签收"):
        expect(area.get_by_role("button",name=label,exact=True)).to_have_count(0)
    research=area.locator('[data-lane="research"]')
    if repaired:
        prior,=step["returns"]
        assert prior["decision"]=="conditional"
        assert sha256(original.replace(b"= 20",b"= 30",1)).hexdigest()==prior["outputDigest"]
        expect(kernel).to_contain_text("未发现明确的算式矛盾")
        expect(kernel.get_by_role("alert")).to_have_count(0)
    else:
        expect(kernel.get_by_role("alert")).to_contain_text("应为 20，原答写的是 30")
    kernel.evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})")
    ui.shot("corrected" if repaired else "disagrees")
    research.locator("summary").click()
    expect(research).to_contain_text("原件记载门下模型审核通过")
    expect(research).to_contain_text(step["review"]["evidenceDigest"])
    if repaired:
        expect(research).to_contain_text("门下模型在第 5 版有条件退回")
        expect(research).to_contain_text("现稿与该退回稿的摘要不同")
        expect(research).to_contain_text(prior["outputDigest"])
    expect(research).to_contain_text(file["sha256"])
    research.evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})")
    ui.shot("receipts")
    before={p.name:(p.stat().st_mtime_ns,p.read_bytes()) for p in folder.glob("*.json")}
    assert action("inspect","重新读取六线任务")==result
    if not ui.pin:
        ui.tap("换一份原件",area)
        expect(area.locator("[data-lane]")).to_have_count(0)
        expect(area).not_to_contain_text(pin)
        expect(area.get_by_label("导出时的 SHA-256")).to_have_value("")
        assert choose(False)==result
        title.click()
        expect(area).not_to_contain_text(pin)
        expect(area.locator("[data-lane]")).to_have_count(0)
        ui.row.update(cleared=True,reselectedWithoutDispatch=True)
    assert before=={p.name:(p.stat().st_mtime_ns,p.read_bytes()) for p in folder.glob("*.json")}
    assert path.read_bytes()==raw
    ui.row.update(snapshot=pin,localLanes=6,received=6,completed=6,attempts=6,ownerAccepted=False,
                  arithmeticConflict=not repaired,originalModelApproved=True,unchangedLedger=True,
                  receipts=[r["receipt"] for r in result["lanes"]],evidenceRevision=step["revision"])

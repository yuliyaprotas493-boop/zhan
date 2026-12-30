"""Select the two-run, six-receipt books summary. Never load the private ledgers into a browser."""
from hashlib import sha256
import json


def localusage(ui):
    from playwright.sync_api import expect
    path=ui.export/"cost-live.json"
    assert path.is_file() and not path.is_symlink() and path.stat().st_size<=4096
    raw=path.read_bytes()
    checksum=sha256(raw).hexdigest()
    # Pin this real trial. Never let the browser or its report ingest arbitrary ledger content.
    assert checksum=="241e3103aa3ba1453e22a6d01a4c03d659ba19600529909f4d3cd36b9aebf2b4"
    data=json.loads(raw)
    account=data["tokenAccount"]
    assert data["stale"] is True and set(data)=={"stale","tokenAccount"}
    assert account["schema"]=="token-account/v1" and account["countedRows"]==6
    assert account["totals"]==dict(input=2630,output=402,total=3032)
    assert [(r["who"],r["rows"],r["total"]) for r in account["byWhoModel"]]==[
        ("menxia.1",3,1906),("hu.1",3,1126)]
    assert ui.api("dialogue/snapshots")["mode"]=="none"
    p=ui.p
    ui.tap("菜单与对话")
    p.get_by_label("搜索工作台").fill("额度与费用")
    p.locator(".drawer-results").get_by_text("额度与费用",exact=True).click()
    area=p.get_by_role("region",name="旧版额度与费用")
    expect(area).to_contain_text("尚未读入",timeout=30000)
    ui.tap("接入旧版快照",area)
    with p.expect_file_chooser() as dialog:
        ui.tap("选择快照文件",area)
    with p.expect_response(lambda r:r.url.endswith("/dialogue/snapshots") and r.request.method=="POST"
                           and r.request.post_data_json.get("op")=="select") as event:
        dialog.value.set_files(dict(name=path.name,mimeType="application/json",buffer=raw))
    metadata=event.value.json()
    assert event.value.ok and metadata["mode"]=="selected"
    assert metadata["actionAllowed"] is metadata["liveDispatch"] is False
    assert metadata["files"]==[dict(name=path.name,size=len(raw),sha256=checksum)]
    expect(area).to_contain_text("已核对 1 份原件")
    expect(area).to_contain_text("旧版快照只反映原记录范围内的计价和估算")
    cost=area.get_by_role("region",name="费用快照")
    expect(cost).to_contain_text("历史快照，时效待核对")
    expect(cost).to_contain_text("3032 词元")
    for text in ("USD ","CNY ","来源记录的费用","渠道估算","估算 ·","实际付款"):
        expect(cost).not_to_contain_text(text)
    cost.get_by_text("旧账署名（美元）",exact=True).click()
    expect(cost.get_by_text("尚无可核对的账单行",exact=True)).to_be_visible()
    group=cost.locator("details").filter(has=p.get_by_text("按旧代号看用量与牌价",exact=True))
    group.locator("summary").click()
    expect(group.locator("dt")).to_have_count(2)
    for entry in account["byWhoModel"]:
        row=group.locator("dl > div").filter(has_text="观测用量 · "+entry["who"])
        expect(row).to_contain_text(f'{entry["total"]} 词元')
        expect(row).to_contain_text(f'{entry["model"]}，{entry["rows"]} 条用量记录，不折算费用')
    expect(group).to_contain_text("也不计入成员实付")
    cost.evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})")
    ui.shot("measured")
    ui.tap("断开本批",area)
    expect(area).to_contain_text("已断开")
    expect(area).to_contain_text("尚未读入")
    expect(area).not_to_contain_text("3032 词元")
    expect(area).not_to_contain_text("menxia.1")
    assert ui.api("dialogue/snapshots")["mode"]=="none" and raw==path.read_bytes()
    ui.row.update(snapshot=checksum,actualPaymentsVerified=False,disconnected=True,**account)

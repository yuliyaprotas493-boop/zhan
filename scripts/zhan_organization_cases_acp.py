"""Read the four unmodified OpenCode exports. No provider, model or account is started here."""
from hashlib import sha256
import json
from pathlib import Path

PROBE="只回复 ok 两个字母, 不要调用任何工具。"
BOOKS="读书会想用已有的书和场地办一场活动，给我一句建议"


def localacp(ui):
    from playwright.sync_api import expect
    p=ui.p
    paths=[Path(path) for path in ui.acp_reports]
    assert len(set(paths))==4 and all(path.name=="acp-live.json" for path in paths)
    original=[path.read_bytes() for path in paths]
    desk=p.get_by_role("region",name="频道记录")
    panel=p.locator(".room-device").get_by_role("region",name="接入旧版快照")
    traces=[]

    def find(label):
        if not ui.aside.get_by_label("搜索工作台").is_visible():
            ui.tap("菜单与对话")
        ui.aside.get_by_label("搜索工作台").fill(label)
        ui.aside.locator(".drawer-results").get_by_text(label,exact=True).click()

    def leave():
        ui.tap("返回",p.locator(".room-device"))
        ui.tap("返回",p.locator(".room-paper").filter(has=p.locator(".room-trace")))

    def expand(label):
        summary=desk.locator("summary").filter(has_text=label).first
        expect(summary).to_be_visible(timeout=35000)
        if not summary.evaluate("s=>s.parentElement.open"):
            summary.click()

    def choose(raw,index):
        find("接入旧版快照")
        label="换一批快照" if index else "选择快照文件"
        expect(ui.btn(label,panel)).to_be_visible(timeout=30000)
        with p.expect_file_chooser() as dialog:
            ui.tap(label,panel)
        with p.expect_response(lambda r:r.url.endswith("/dialogue/snapshots") and r.request.method=="POST"
                               and r.request.post_data_json.get("op")=="select") as event:
            dialog.value.set_files([dict(name="acp-live.json",mimeType="application/json",buffer=raw)])
        assert event.value.ok
        result=event.value.json()
        assert result["mode"]=="selected" and result["liveDispatch"] is result["actionAllowed"] is False
        file,=result["files"]
        assert file==dict(name="acp-live.json",size=len(raw),sha256=sha256(raw).hexdigest())
        expect(panel).to_contain_text("已核对 1 份原件")
        leave()
        find("频道任务")
        expand("线路与审批")
        expand("ACP 会话探测")
        return file["sha256"]

    def compare(kind,content,match):
        before=ui.row["posts"].count("dialogue/snapshots")
        with p.expect_file_chooser() as dialog:
            ui.tap("核对"+kind+"原件",desk)
        dialog.value.set_files([dict(name="local-only.txt",mimeType="text/plain",buffer=content)])
        expect(desk).to_contain_text(kind+"原件摘要"+("一致。" if match else "不一致"))
        assert ui.row["posts"].count("dialogue/snapshots")==before

    assert ui.api("dialogue/snapshots")["mode"]=="none"
    modes=["check","denied","prompt","prompt"]
    labels=["本机已建会话，未提问","零额度，已拒绝提问","本机记录收到回复","本机记录收到回复"]
    for index,(raw,mode,label,name) in enumerate(zip(original,modes,labels,["handshake","refusal","probe","question"],strict=True)):
        probe,=json.loads(raw)["providers"]
        data=probe["local"]
        assert probe["provider"]=="opencode" and probe["permissionRequests"]==0
        assert probe["agent"]==dict(name="OpenCode",version="1.19.6") and probe["protocolVersion"]==1
        assert probe["stage"]==["done-no-prompt","session/prompt","done","done"][index]
        assert data["mode"]==mode and data["network"]=="loopback" and data["model"]=="Qwen3-4B-Q4_K_M"
        assert data["requests"]==int(index>0) and data["calls"]==data["limit"]==int(index>=2)
        assert probe["ok"] is (index!=1) and probe["stopReason"]==("end_turn" if index>=2 else None)
        assert data["error"]==("budget_denied" if index==1 else None)
        snapshot=choose(raw,index)
        view=ui.api("channel-desk")
        assert view["connected"] and view["liveDispatch"] is view["actionAllowed"] is False
        group,=view["lines"]
        row,=group["rows"]
        assert group["source"]=="acp-live.json" and row["local"]==data and row["label"]==label
        item=desk.locator("li").filter(has=p.get_by_text("OpenCode",exact=True))
        expect(item).to_have_count(1)
        for text in [label,"1.19.6 · ACP v1","仅本机回环","权限请求 0 次",data["model"],
                     f'推理 {data["calls"]} / {data["limit"]} 次',f'会话总耗时 {data["elapsedMs"]/1000:.3f} 秒']:
            expect(item).to_contain_text(text)
        if index>=2:
            usage=data["usage"]
            assert usage["total"]==usage["prompt"]+usage["completion"]
            expect(item).to_contain_text(f'输入 {usage["prompt"]} · 输出 {usage["completion"]} · 合计 {usage["total"]} 个词元')
            expect(item).to_contain_text(f'首段回复 {data["firstChunkMs"]/1000:.3f} 秒')
            expect(item).to_contain_text(f'推理 {data["inferenceMs"]/1000:.3f} 秒')
        else:
            assert data["usage"] is data["firstChunkMs"] is data["replyDigest"] is None
            expect(item).not_to_contain_text("首段回复")
            expect(item).not_to_contain_text("个词元")
        if index==1:
            expect(item).to_contain_text("没有生成回复")
        item.scroll_into_view_if_needed()
        ui.shot(name)
        if index:
            expand("核对原文摘要")
            question=(BOOKS if index==3 else PROBE).encode()
            assert sha256(question).hexdigest()==data["requestDigest"]
            assert item.locator("code").all_text_contents()==[s for s in [data["requestDigest"],data["replyDigest"]] if s]
            compare("提问",question+b"\n",False)
            compare("提问",question,True)
            if index<2:
                expect(ui.btn("核对回复原件",desk)).to_have_count(0)
            else:
                compare("回复",question,False)
            assert not any(text in item.inner_text() for text in (PROBE,BOOKS,"local-only.txt"))
            if index==3:
                item.locator("details").scroll_into_view_if_needed()
                ui.shot("digests")
        else:
            expect(item.locator("details")).to_have_count(0)
        traces.append(dict(snapshot=snapshot,stage=probe["stage"],**data))
    assert traces[1]["requestDigest"]==traces[2]["requestDigest"]!=traces[3]["requestDigest"]
    assert traces[2]["replyDigest"]!=traces[3]["replyDigest"]
    find("接入旧版快照")
    ui.tap("断开本批",panel)
    expect(panel).to_contain_text("已断开")
    assert ui.api("dialogue/snapshots")["mode"]=="none" and not ui.api("channel-desk")["connected"]
    assert ui.row["posts"].count("channel-desk/decide")==0
    leave()
    find("频道任务")
    expect(desk.get_by_role("button",name="接入旧版快照")).to_be_visible(timeout=30000)
    expect(desk).not_to_contain_text("OpenCode")
    assert original==[path.read_bytes() for path in paths]
    ui.row.update(acpReports=traces,localChecks=True,disconnected=True)

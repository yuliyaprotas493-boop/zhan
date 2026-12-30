"""Read unmodified local ACP and CrewVela exports. No provider, model or account is started here."""
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

PROBE="只回复 ok 两个字母, 不要调用任何工具。"
BOOKS="读书会想用已有的书和场地办一场活动，给我一句建议"


def qwenacp(ui):
    _reports(ui,crew=False,qwen=True)


def localacp(ui):
    _reports(ui,crew=False)


def localcrew(ui):
    _reports(ui,crew=True)


def _reports(ui,*,crew,qwen=False):
    client="Qwen Code" if qwen else "OpenCode"
    from playwright.sync_api import expect
    p=ui.p
    paths=[Path(path) for path in (ui.crew_reports if crew else ui.acp_reports)]
    filename="crewvela-results.json" if crew else "acp-live.json"
    assert len(set(paths))==(2 if crew else 4) and all(path.name==filename for path in paths)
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
            dialog.value.set_files([dict(name=filename,mimeType="application/json",buffer=raw)])
        assert event.value.ok
        result=event.value.json()
        assert result["mode"]=="selected" and result["liveDispatch"] is result["actionAllowed"] is False
        file,=result["files"]
        assert file==dict(name=filename,size=len(raw),sha256=sha256(raw).hexdigest())
        expect(panel).to_contain_text("已核对 1 份原件")
        leave()
        find("频道任务")
        expand("线路与审批")
        expand("CrewVela 会话结果" if crew else "ACP 会话探测")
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
    names=["handshake","refusal","probe","question"]
    for i,(raw,index) in enumerate(zip(original,[1,3] if crew else range(4),strict=True)):
        mode,label,name=modes[index],labels[index],names[index]
        probe,=json.loads(raw)["records" if crew else "providers"]
        data=probe["local"]
        if crew:
            assert probe["member"]=="opencode-free" and probe["dispatchStarted"] is True and probe["exit"]==int(index==1)
            assert data["schema"]=="zhan-crewvela-local/v1" and data["version"]=="1.19.6"
            assert "firstChunkMs" not in data and len(data["resultDigest"])==64
        else:
            assert probe["provider"]==("qwen-code" if qwen else "opencode") and probe["permissionRequests"]==0
            assert probe["agent"]==(dict(name="qwen-code",title=client,version="0.34.0") if qwen else
                                   dict(name=client,version="1.19.6")) and probe["protocolVersion"]==1
            assert probe["stage"]==["done-no-prompt","session/prompt","done","done"][index]
            assert probe["stopReason"]==("end_turn" if index>=2 else None)
        assert data["mode"]==mode and data["network"]=="loopback" and data["model"]=="Qwen3-4B-Q4_K_M"
        assert data["requests"]==int(index>0) and data["calls"]==data["limit"]==int(index>=2)
        assert probe["ok"] is (index!=1)
        assert data["error"]==("budget_denied" if index==1 else None)
        snapshot=choose(raw,i)
        view=ui.api("channel-desk")
        assert view["connected"] and view["liveDispatch"] is view["actionAllowed"] is False
        group,=view["lines"]
        row,=group["rows"]
        assert group["source"]==filename and row["local"]==data and row["label"]==label
        item=desk.locator("li").filter(has=p.get_by_text("OpenCode 本机" if crew else client,exact=True))
        expect(desk.locator(".cd-connections > summary").filter(has_text="线路与审批")).to_have_count(1)
        expect(item).to_have_count(1)
        if crew:
            assert row["at"]==int(datetime.fromisoformat(probe["ts"]).timestamp()*1000)
            expect(item).not_to_contain_text("免费")
            expect(item).not_to_contain_text("首段回复")
            expect(desk).to_contain_text("未核实签名或线上额度")
        specific=["1.19.6 命令行"] if crew else [("0.34.0" if qwen else "1.19.6")+" · ACP v1","权限请求 0 次"]
        for text in [label,*specific,"仅本机回环",data["model"],
                     f'推理 {data["calls"]} / {data["limit"]} 次',f'会话总耗时 {data["elapsedMs"]/1000:.3f} 秒']:
            expect(item).to_contain_text(text)
        if index>=2:
            usage=data["usage"]
            assert usage["total"]==usage["prompt"]+usage["completion"]
            expect(item).to_contain_text(f'输入 {usage["prompt"]} · 输出 {usage["completion"]} · 合计 {usage["total"]} 个词元')
            if not crew:
                expect(item).to_contain_text(f'首段回复 {data["firstChunkMs"]/1000:.3f} 秒')
            expect(item).to_contain_text(f'推理 {data["inferenceMs"]/1000:.3f} 秒')
        else:
            assert data["usage"] is data["replyDigest"] is None
            assert crew or data["firstChunkMs"] is None
            expect(item).not_to_contain_text("首段回复")
            expect(item).not_to_contain_text("个词元")
        if index==1:
            expect(item).to_contain_text("没有生成回复")
        item.scroll_into_view_if_needed()
        ui.shot(name)
        if index:
            expand("核对原文摘要")
            question=(BOOKS if crew or index==3 else PROBE).encode()
            assert sha256(question).hexdigest()==data["requestDigest"]
            digests=[data["requestDigest"],data["replyDigest"]]
            if crew:
                digests.append(data["resultDigest"])
            assert item.locator("code").all_text_contents()==[s for s in digests if s]
            compare("提问",question+b"\n",False)
            compare("提问",question,True)
            if index<2:
                expect(ui.btn("核对回复原件",desk)).to_have_count(0)
            else:
                compare("回复",question,False)
            assert not any(text in item.inner_text() for text in (PROBE,BOOKS,"local-only.txt"))
            if index==3:
                item.locator("details").evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})")
                ui.shot("digests")
        else:
            expect(item.locator("details")).to_have_count(0)
        extra=dict(exit=probe["exit"]) if crew else dict(stage=probe["stage"])
        traces.append(dict(snapshot=snapshot,**extra,**data))
    if crew:
        assert traces[0]["requestDigest"]==traces[1]["requestDigest"]
        assert traces[0]["resultDigest"]!=traces[1]["resultDigest"]
    else:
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
    expect(desk).not_to_contain_text(client)
    assert original==[path.read_bytes() for path in paths]
    ui.row["crewReports" if crew else "acpReports"]=traces
    ui.row.update(localChecks=True,disconnected=True)

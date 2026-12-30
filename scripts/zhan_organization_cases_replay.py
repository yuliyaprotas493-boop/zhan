"""Exercise offline additions from an isolated, enrolled Orca goal in a single installed V9."""
from base64 import b64decode, b64encode
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import subprocess
import sys


ROOT=Path(__file__).resolve().parents[1]
NAME="orca-replay.json"


def _fixture():
    """Original ledger, owner CLI and exporter. No SSH process, dispatcher or notifications."""
    sys.path.insert(0,str(ROOT/"backend"))
    from stage_e.test_orca_replay import Replay
    case=Replay()
    try:
        case.setUp()
        config=case.root/"config.json"
        digest=json.loads(config.read_bytes())["goals"][0]["authorizationDigest"]
        def owner(command):
            args=[sys.executable,"-B",str(ROOT/"backend/orca/mobile_goal.py"),
                  str(config),case.goal,digest,"--owner"]
            response=subprocess.run(args,capture_output=True,timeout=30,
                env=dict(os.environ,SSH_ORIGINAL_COMMAND=command))
            assert response.returncode==0
            return json.loads(response.stdout)
        cursor=owner("sync")["events"]["cursor"]
        assert cursor==3
        pin=None
        for count in (0,23,205):
            go=sys.stdin.readline()
            if not go:
                return
            assert go.strip()==str(count)
            case.events(count)
            events=owner("events "+str(cursor))
            assert events["resetRequired"] is (count>200)
            assert events["cursor"]==events["latest"]==cursor+count
            actual=[e["seq"] for e in events["items"]]
            assert actual==([] if count>200 else list(range(cursor+1,cursor+count+1)))
            pin=case.export(pin)
            raw=case.file.read_bytes()
            data=json.loads(raw)
            assert data["latest"]==events["cursor"] and data["floor"]==max(0,data["latest"]-200)
            if count==23:
                assert actual==[e["seq"] for e in data["items"] if e["seq"]>cursor]
            cursor=events["cursor"]
            print(json.dumps(dict(data=b64encode(raw).decode(),pin=pin)),flush=True)
    finally:
        case.doCleanups()


@contextmanager
def _writer(home):
    # Advance only when the browser has established its baseline or gone offline.
    env=dict(PATH=os.defpath,HOME=str(home),TMPDIR=str(home),LANG="C.UTF-8",
             CONSOLE_CORE_BIN=str(ROOT/"backend/core-rust/target/release/console-core"))
    with subprocess.Popen([sys.executable,"-IB",__file__],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          cwd=home,env=env,text=True) as child:
        def advance(count):
            print(count,file=child.stdin,flush=True)
            assert select.select([child.stdout],[],[],90)[0], "原工程导出事件超时"
            line=child.stdout.readline()
            assert line, "原工程事件导出未完成"
            packet=json.loads(line)
            assert sha256(b64decode(packet["data"],validate=True)).hexdigest()==packet["pin"]
            return packet
        try:
            yield advance
        finally:
            child.stdin.close()
            try:
                assert child.wait(timeout=30)==0
            except subprocess.TimeoutExpired:
                child.terminate()
                raise


def replaycopy(ui):
    from playwright.sync_api import expect
    p=ui.p
    ui.menu("活动与用量")
    area=p.locator(".orca-replay")
    area.locator("summary").first.click()
    pin=area.get_by_role("textbox",name="导出时保存的 SHA-256")
    picker=area.get_by_label("选择事件副本文件")
    rows=area.locator(".or-event")
    saved=ui.home/"owner-selected-replay-fixture.json"
    def response(op):
        return p.expect_response(lambda r:r.url.endswith("/dialogue/replay") and
            r.request.method=="POST" and r.request.post_data_json.get("op")==op)
    def page(reply):
        assert reply.ok
        data=reply.json()
        assert data["actionAllowed"] is False and data["mode"]=="copy"
        assert "PRIVATE_BODY_DO_NOT_EXPORT" not in str(data) and str(ui.home) not in str(data)
        return data
    def pick(packet,wrong=False):
        picker.set_input_files(dict(name=NAME,mimeType="application/json",buffer=b64decode(packet["data"])))
        pin.fill("0"*64 if wrong else packet["pin"].upper())
        if wrong:
            sent=ui.row["posts"].count("dialogue/replay")
            ui.tap("核对并查看",area)
            expect(area.get_by_role("alert")).to_contain_text("不一致")
            assert ui.row["posts"].count("dialogue/replay")==sent
            return
        with response("select") as reply:
            ui.tap("核对并查看",area)
        value=page(reply.value)
        assert value["snapshot"]==packet["pin"]
        expect(area).to_contain_text("本次选择的事件副本")
        return value
    def change_while_offline(advance,count,previous):
        ui.ctx.set_offline(True)
        try:
            expect(area).to_contain_text("已断网")
            expect(rows).to_have_count(0)
            sent=ui.row["posts"].count("dialogue/replay")
            packet=advance(count)
            assert ui.row["posts"].count("dialogue/replay")==sent
            if count==23:
                ui.shot("offline")
        finally:
            with response(None) as reconnected:
                ui.ctx.set_offline(False)
        # A network reconnect must neither discover an unselected file nor
        # silently accept the newer snapshot or advance a saved position.
        same=page(reconnected.value)
        assert same==previous
        expect(area).to_contain_text("当前副本没有后续事件")
        ui.tap("选择新版副本",area)
        return packet
    def unavailable_while_pending(previous):
        expect(rows).to_have_count(20)
        # Some browsers exempt loopback from offline mode. Also interrupt
        # this one read, then let the real installed app answer after recovery.
        endpoint=ui.origin+"/api/stage-e/dialogue/replay"
        def unavailable(route):
            route.abort("internetdisconnected")
        p.route(endpoint,unavailable)
        ui.ctx.set_offline(True)
        try:
            expect(area).to_contain_text("已断网")
            expect(rows).to_have_count(0)
            with p.expect_event("requestfailed",predicate=lambda r:r.url==endpoint) as failed:
                ui.tap("尝试核对本机",area)
            request=failed.value
            assert request.method=="POST" and set(request.post_data_json)=={"copy","stamp"}
            expect(area.get_by_role("alert")).to_contain_text("阅读位置未更改")
            expect(rows).to_have_count(0)
            expect(area).not_to_contain_text("这份副本还有")
            expect(area).not_to_contain_text("本页已看完")
            ui.shot("local-unavailable")
        finally:
            p.unroute(endpoint,unavailable)
            with response(None) as recovered:
                ui.ctx.set_offline(False)
        assert page(recovered.value)==previous
        expect(rows.first.locator("summary span")).to_have_text("4")
    expect(area).to_contain_text("尚未选择事件副本",timeout=20000)
    expect(pin).to_have_value("")
    if not ui.fresh:
        expect(rows).to_have_count(0)
        ui.shot("not-retained")
        resumed=pick(json.loads(saved.read_bytes()))
        assert resumed["position"]==31 and resumed["items"][0]["seq"]==32
        expect(rows.first.locator("summary span")).to_have_text("32")
        ui.shot("resumed")
        ui.tap("断开此副本",area)
        expect(pin).to_have_value("")
        expect(rows).to_have_count(0)
        ui.row.update(reselectedAfterRestart=True,position=31,released=True)
        return
    with _writer(ui.home) as advance:
        first=advance(0)
        pick(first,wrong=True)
        ui.shot("mismatch")
        selected=pick(first)
        assert selected["state"]=="first" and selected["latest"]==3
        with response("baseline") as reply:
            ui.tap("从当前快照起跟踪",area)
        baseline=page(reply.value)
        assert baseline["position"]==3
        expect(area).to_contain_text("跟踪起点在第 3 条之后")
        ui.shot("baseline")
        added=change_while_offline(advance,23,baseline)
        pending=pick(added)
        assert pending["source"]==baseline["source"] and pending["position"]==3
        expect(area).to_contain_text("这份副本还有 23 条可读")
        unavailable_while_pending(pending)
        seen=[]
        for size in (20,3):
            expect(rows).to_have_count(size)
            batch=[int(v) for v in rows.locator("summary span").all_inner_texts()]
            assert batch==list(range(4+len(seen),4+len(seen)+size))
            seen.extend(batch)
            rows.first.locator("summary").click()
            rows.first.scroll_into_view_if_needed()
            ui.shot("from-"+str(batch[0]))
            with response("seen") as reply:
                ui.tap("本页已看完，继续" if size==20 else "本页已看完",area)
            last=page(reply.value)
            assert last["position"]==batch[-1]
        expect(rows).to_have_count(0)
        assert seen==list(range(4,27)) and last["state"]=="current"
        gap=change_while_offline(advance,205,last)
        lost=pick(gap)
        assert lost["state"]=="gap" and lost["position"]==26 and lost["floor"]==31
        assert lost["latest"]==231 and lost["source"]==baseline["source"]
        expect(area).to_contain_text("接下来的 5 条已不在保留范围内")
        expect(rows).to_have_count(0)
        ui.shot("gap")
        with response("start") as reply:
            ui.tap("接受断档，从第 32 条起看",area)
        assert page(reply.value)["position"]==31
        expect(rows.first.locator("summary span")).to_have_text("32")
        ui.shot("continued")
        # Only the test driver keeps this original export to pick after a restart.
        with saved.open("x") as handle:
            json.dump(gap,handle)
        ui.row.update(reconnects=3,originalOwnerCLI=True,rejectedPinBeforeUpload=True,unavailableReadKeptPosition=True,
                      manuallyConfirmed=seen,missing=[27,28,29,30,31],firstAvailable=32)


if __name__=="__main__":
    _fixture()

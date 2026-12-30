"""Verify the second local books trial using only its original, pinned Orca export."""
from base64 import b64decode
from hashlib import sha256
import json
import re


def _checked_return(ui,area,step,prior):
    from playwright.sync_api import expect
    assert prior["decision"]=="conditional" and prior["method"]=="model" and prior["reviewer"]=="menxia.1"
    assert 0<prior["claimRevision"]<prior["revision"]<step["revision"]
    assert sha256(prior["reason"].encode()).hexdigest()==prior["evidenceDigest"]
    assert "20" in prior["reason"] and "30" in prior["reason"]
    previous=area.locator("details").filter(has_text="第 1 次返工前")
    expect(previous.locator("summary")).to_contain_text("有条件，未通过")
    previous.locator("summary").click()
    expect(previous).to_contain_text(f'作者在第 {prior["claimRevision"]} 版领取任务，门下模型在第 {prior["revision"]} 版退回。')
    expect(previous).to_contain_text(prior["reason"])
    assert previous.locator("code").all_text_contents()==[prior["outputDigest"],prior["evidenceDigest"]]
    previous.scroll_into_view_if_needed()
    ui.shot("conditional")
    previous.locator("summary").click()


def reviewrepair(ui):
    from playwright.sync_api import expect
    path=ui.export/"orca-evidence.json"
    original=path.read_bytes()
    snapshot=sha256(original).hexdigest()
    data=json.loads(original)
    step,=data["steps"]
    assert data["schema"]=="orca-evidence/v1" and data["dispatchCount"]==2
    assert step["seat"]=="hu.1" and step["action"]=="budget" and step["repairs"]==1
    prior,=step["returns"]
    ui.tap("菜单与对话")
    ui.aside.get_by_role("searchbox",name="搜索工作台").fill("旧版目标")
    ui.aside.locator("[data-result]").filter(has_text="旧版目标与独审").first.click()
    area=ui.p.get_by_role("region",name="旧版目标与独审")
    def reply():
        return ui.p.expect_response(lambda r:r.url.endswith("/dialogue/evidence") and r.request.method=="POST")
    with reply() as opened:
        ui.tap("旧版目标与独审",area)
    result=opened.value.json()
    assert opened.value.ok and result["actionAllowed"] is False and result["connected"]
    assert result["snapshot"]==snapshot and result["steps"]==data["steps"]
    assert result["phase"]==data["phase"]=="waiting_user_acceptance"
    expect(area).to_contain_text(snapshot,timeout=20000)
    expect(area).to_contain_text("已调度 2 次")
    expect(area).to_contain_text(f'步骤版本 {step["revision"]} · 返工 1 次')
    expect(area.get_by_role("button",name=re.compile("签收|验收|批准|审批|通过"))).to_have_count(0)
    expect(area).not_to_contain_text("本人已验收")
    _checked_return(ui,area,step,prior)
    ui.row.update(snapshot=snapshot,firstDecision=prior["decision"],returnedRevision=prior["revision"],
                  returnedOutput=prior["outputDigest"],repairs=1,revision=step["revision"],ownerAccepted=False)
    _rechecked(ui,area,reply,data,step,prior,result)
    assert original==path.read_bytes()


def _rechecked(ui,area,reply,data,step,prior,result):
    from playwright.sync_api import expect
    review=step["review"]
    assert step["state"]=="accepted" and review["decision"]=="approve"
    assert review["method"]=="model" and review["reviewer"]=="menxia.1"
    assert review["evidenceDigest"]!=prior["evidenceDigest"]
    file,=data["files"]
    assert file["step"]==0 and file["kind"]=="txt"
    assert file["revision"]==review["revision"]==step["revision"]>prior["revision"]
    raw=b64decode(file["base64"],validate=True)
    digest=sha256(raw).hexdigest()
    assert file["sha256"]==file["outputDigest"]==review["outputDigest"]==step["outputDigest"]==digest
    assert digest!=prior["outputDigest"] and len(raw)==file["size"]
    assert result["files"]==[{k:v for k,v in file.items() if k!="base64"}]
    expect(area).to_contain_text("等待本人验收")
    expect(area).to_contain_text("副本记载已通过独审")
    expect(area.locator(".orca-mismatch")).to_have_count(0)
    current=area.locator("details").filter(has_text="门下独审")
    expect(current.locator("summary")).to_contain_text("模型审核")
    current.locator("summary").click()
    expect(current).to_contain_text(f'副本记载通过，绑定本步骤第 {step["revision"]} 版。')
    assert current.locator("code").all_text_contents()==[digest,review["evidenceDigest"]]
    current.scroll_into_view_if_needed()
    ui.shot("rechecked")
    current.locator("summary").click()

    def same_attachment(response):
        req=dict(snapshot=result["snapshot"],source=result["source"],file=0,sha256=digest,offset=0)
        assert response.ok and response.request.post_data_json==req
        received=response.json()
        assert received["connected"] and received["actionAllowed"] is False
        assert all(received[key]==value for key,value in req.items() if key!="offset")
        assert received["revision"]==step["revision"] and received["outputDigest"]==digest
        part,=received["parts"]
        assert part["offset"]==0 and part["next"] is None and part["sha256"]==digest
        assert b64decode(part["base64"],validate=True)==raw

    with reply() as fetched:
        area.get_by_role("button",name=re.compile("^查看附件 1")).click()
    same_attachment(fetched.value)
    output=area.locator("pre")
    expect(output).to_be_visible(timeout=20000)
    assert output.text_content().encode()==raw
    assert raw.decode().splitlines()==["算式：120 - (3 * 25 + 25) = 20","总支出：3 * 25 + 25 = 100",
                                      "结余：120 - 100 = 20","未超支"]
    # Only the first equality changed. The digest of the old submission is in the signed return.
    assert sha256(raw.replace(b"= 20",b"= 30",1)).hexdigest()==prior["outputDigest"]
    output.scroll_into_view_if_needed()
    ui.shot("repaired-output")
    with ui.p.expect_download() as delivered,reply() as repeated:
        ui.tap("核对并下载附件 1",area)
    same_attachment(repeated.value)
    assert delivered.value.suggested_filename==f'步骤1-第{step["revision"]}版-附件1.txt'
    assert delivered.value.path().read_bytes()==raw
    assert ui.row["posts"].count("dialogue/evidence")==3
    ui.row.update(modelDecision=review["decision"],arithmeticConflict=False,downloadBytes=len(raw),
                  outputDigest=digest,evidenceDigest=review["evidenceDigest"],dispatches=data["dispatchCount"])

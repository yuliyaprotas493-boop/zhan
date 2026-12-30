"""Offline browser test of a real, unexecuted manual goal. No author or review is simulated."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
NAME = "orca-evidence.json"


def _source():
    # Reuse the original manual enrollment and exporter, isolated from the installed app.
    sys.path.insert(0,str(ROOT/"backend"))
    from stage_e.test_orca_evidence import Evidence
    with TemporaryDirectory() as folder, TemporaryDirectory() as out:
        case=Evidence()
        case.root, case.out=Path(folder), Path(out)
        case.enroll()
        result=case.export()
        assert result.returncode==0
        raw=(case.out/NAME).read_bytes()
        assert sha256(raw).hexdigest()==result.stdout.strip()
        data=json.loads(raw)
        assert not data["files"] and not data["dispatchCount"] and not any("review" in s for s in data["steps"])
        sys.stdout.buffer.write(raw)


def orcacopy(ui):
    from playwright.sync_api import expect
    raw=subprocess.check_output([sys.executable,"-IB",__file__],timeout=90,cwd=ui.home,
        env=dict(PATH=os.defpath,HOME=str(ui.home),TMPDIR=str(ui.home),LANG="C.UTF-8",
                 CONSOLE_CORE_BIN=str(ROOT/"backend/core-rust/target/release/console-core")))
    digest=sha256(raw).hexdigest()
    ui.tap("菜单与对话")
    ui.aside.get_by_role("searchbox",name="搜索工作台").fill("旧版目标")
    ui.aside.locator("[data-result]").filter(has_text="旧版目标与独审").first.click()
    area=ui.p.get_by_role("region",name="旧版目标与独审")
    ui.tap("旧版目标与独审",area)
    pin=area.get_by_role("textbox",name="导出时保存的 SHA-256")
    picker=area.get_by_label("选择目标副本文件")
    def empty():
        expect(pin).to_have_value("",timeout=20000)
        expect(area.locator("ol>li")).to_have_count(0)
        expect(ui.btn("核对并查看",area)).to_be_disabled()
    def select(blob,expected):
        picker.set_input_files(dict(name=NAME,mimeType="application/json",buffer=blob))
        pin.fill(expected)
        ui.tap("核对并查看",area)
    empty()
    assert ui.row["posts"].count("dialogue/evidence")==1
    select(raw,"0"*64)
    expect(area.get_by_role("alert")).to_contain_text("不一致")
    assert ui.row["posts"].count("dialogue/evidence")==1
    ui.shot("mismatch")
    # Invalid transport fixture with correct checksum and no review. Reject the extra field.
    extra=json.dumps(dict(json.loads(raw),unexpected="x"*800000)).encode()
    select(extra,sha256(extra).hexdigest())
    expect(area.get_by_role("alert")).to_contain_text("暂时无法查看")
    expect(area.locator("ol>li")).to_have_count(0)
    select(raw,digest.upper())
    expect(area).to_contain_text("本次选择的副本",timeout=20000)
    expect(area).to_contain_text("前置步骤 1")
    expect(area).to_contain_text("已调度 0 次")
    expect(area).to_contain_text(digest)
    expect(area.locator("ol>li")).to_have_count(2)
    expect(area.locator("details")).to_have_count(0)
    expect(area).not_to_contain_text("个人原文")
    expect(area).not_to_contain_text("通过独审")
    expect(area).not_to_contain_text("下载附件")
    ui.tap("重新核对副本",area)
    expect(ui.btn("断开此副本",area)).to_be_enabled(timeout=20000)
    ui.shot("checked")
    ui.tap("断开此副本",area)
    empty()
    ui.shot("released")
    # Leave a selected file open during shutdown. Neither service nor browser should retain it.
    select(raw,digest)
    expect(area).to_contain_text("本次选择的副本",timeout=20000)
    ui.row.update(manualGoal=True,dispatches=0,reviewReceipts=0,rejectedPinBeforeUpload=True)


def reviewfile(ui):
    """Observe the real local reviewer mistake in an unedited, pinned export."""
    import re
    from playwright.sync_api import expect
    raw=(ui.export/"orca-evidence.json").read_bytes()
    data=json.loads(raw)
    first, = data["steps"]
    file, = data["files"]
    assert first["review"]["method"]=="model" and first["review"]["decision"]=="approve"
    assert first["review"]["outputDigest"]==file["outputDigest"]==file["sha256"]
    ui.tap("菜单与对话")
    ui.aside.get_by_role("searchbox",name="搜索工作台").fill("旧版目标")
    ui.aside.locator("[data-result]").filter(has_text="旧版目标与独审").first.click()
    area=ui.p.get_by_role("region",name="旧版目标与独审")
    ui.tap("旧版目标与独审",area)
    expect(area).to_contain_text(sha256(raw).hexdigest(),timeout=20000)
    expect(area).to_contain_text("附件 1 的算式有误")
    expect(area).to_contain_text("应为 20，原答写的是 30")
    area.locator("summary").filter(has_text="模型审核").click()
    expect(area).to_contain_text(first["review"]["evidenceDigest"])
    expect(area).to_contain_text("副本记载通过")
    area.get_by_role("alert").first.scroll_into_view_if_needed()
    ui.shot("review-disagrees")
    area.get_by_role("button",name=re.compile("^查看附件 1")).click()
    expect(area.locator("pre")).to_contain_text("120 - (3 * 25 + 25) = 30",timeout=20000)
    original=area.locator("pre").inner_text().encode()
    assert sha256(original).hexdigest()==file["sha256"]
    ui.shot("original")
    with ui.p.expect_download() as delivered:
        ui.tap("核对并下载附件 1",area)
    assert delivered.value.path().read_bytes()==original
    assert ui.row["posts"].count("dialogue/evidence")>=3
    assert raw==(ui.export/"orca-evidence.json").read_bytes()
    ui.row.update(modelDecision="approve",arithmeticConflict=True,ownerAccepted=False,
                  outputDigest=file["sha256"],downloadBytes=len(original),revision=first["revision"],
                  evidenceDigest=first["review"]["evidenceDigest"],snapshot=sha256(raw).hexdigest())


if __name__=="__main__":
    _source()

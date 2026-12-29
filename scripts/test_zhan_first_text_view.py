"""Offline ZM-18 sheet checks with synthetic files, programs and callbacks."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess

from playwright.sync_api import expect, sync_playwright

_fixture = runpy.run_path(str(Path(__file__).with_name("test_zhan_receipt_choice_view.py")))
BUILD, ROOT = _fixture["BUILD"], _fixture["ROOT"]

APP = r"""
import {createElement} from "react";
import {createRoot} from "react-dom/client";
import "./src/stage-e-genui/v9/styles/prototype-v9.css";
import "./src/stage-e-genui/v9/styles/wishes.css";
import {ProjectInputError} from "./src/stage-e-genui/projectShelf";
import {ProjectShelfSheet} from "./src/stage-e-genui/v9/ProjectShelfSheet";
const root = createRoot(document.querySelector("main"));
let key = 0;
window.mount = mode => {
  window.calls = [];
  const source = {topicId:"d-"+"1".repeat(24), revision:3, text:"把「old」改成「new」。"};
  const row = {id:"1".repeat(64), title:"说明", orders:2, remaining:2, sources:2, assigned:false};
  const offer = {...source, ...row, preview:"a".repeat(64),
    engineer:{member:"local-text-editor", family:"rust-text-edit-v1", instance:"engineer", public_key:"2".repeat(64)},
    reviewer:{member:"local-text-auditor", family:"python-text-check-v1", instance:"reviewer", public_key:"3".repeat(64)},
    files:[{path:"one.md", size:7, sha256:"4".repeat(64)}, {path:"two.txt", size:4, sha256:"5".repeat(64)}],
    textPlan:{before:"old", after:"new", matches:{"one.md":2}}};
  let checked;
  const commission = {
    list:async()=>({items:mode==="old"?[row]:[], blocked:0}),
    preview:async()=>checked=offer,
    prepare:mode==="legacy"?undefined:async(note,input,signal)=>{
      const valid = note===source && input.localText===true && !("engineer" in input || "reviewer" in input)
        && input.title===row.title && input.orders===row.orders && input.sources.map(f=>f.name).join()==="one.md,two.txt";
      window.calls.push(valid?"prepare":"wrong");
      if(mode==="wait") await new Promise(resolve=>signal.addEventListener("abort",()=>{
        window.calls.push("abort"); resolve();
      }));
      if(mode==="miss") throw new ProjectInputError("没有匹配，请重新选文件。");
      const changes = {
        quota:{remaining:1}, source:{revision:4}, creating:{creating:false},
        role:{reviewer:offer.engineer}, file:{files:[...offer.files].reverse()},
        words:{textPlan:{...offer.textPlan, before:"ol"}},
        count:{textPlan:{...offer.textPlan, matches:{"one.md":0}}},
        outside:{textPlan:{...offer.textPlan, matches:{"three.md":1}}}
      };
      return checked=Object.freeze({...offer, creating:true, ...changes[mode]});
    },
    give:async item=>{
      window.calls.push(item===checked?"give":"wrong");
      if(mode==="fail") throw new Error("interrupted");
    }
  };
  window.reads=[];
  const m = {shelfCommission:source, closeShelf:()=>root.render(null),
    discussions:{
      subscribe:(f,recheck)=>{window.changeIdea=f;window.note=recheck;return ()=>{};},
      read:async id=>{
        window.reads.push(id===source.topicId);
        return {...source, id, status:"open", actionAllowed:false, history:[{kind:"create"}],
          textRevisionReady:mode!=="withdraw"};
      }
    }};
  root.render(createElement(ProjectShelfSheet,{key:++key,m,client:{mode:"personal",commission}}));
};
"""


def exercise(page):
    def button(label):
        return page.get_by_role("button", name=label, exact=True)

    def mount(mode):
        page.evaluate("mode=>window.mount(mode)", mode)
        expect(page.get_by_role("dialog", name="选择本机文字工程")).to_be_visible()

    start = button("选择文件新建工程")
    check = button("核对授权范围")
    give = button("授权新建并交办")
    dialog = page.get_by_role("dialog")
    alert = page.get_by_role("alert")

    def prepare(mode):
        mount(mode)
        expect(dialog).not_to_contain_text("返回原话")
        start.click()
        expect(dialog).not_to_contain_text("普通受托工程")
        expect(dialog).to_contain_text("首次核对会创建两个本机程序的长期身份")
        page.get_by_label("项目名称").fill("说明")
        page.get_by_label("工单上限", exact=True).fill("2")
        page.evaluate("window.dispatchEvent(new Event('blur'))")  # native picker
        page.get_by_label("选择文本文件").set_input_files([
            dict(name="one.md", mimeType="text/plain", buffer=b"old old"),
            dict(name="two.txt", mimeType="text/plain", buffer=b"keep"),
        ])
        assert page.evaluate("window.calls") == []
        if mode=="echo":
            page.evaluate("window.note()")
            expect(check).to_be_enabled()
            assert page.evaluate("window.reads")==[True]
        check.click()
        assert page.evaluate("window.calls") == ["prepare"]

    mount("legacy")
    expect(start).to_have_count(0)
    expect(dialog).to_contain_text("返回原话")
    mount("old")
    button("说明").click()
    button("打开并交办").click()
    assert page.evaluate("window.calls") == ["give"]

    for mode in ("quota", "source", "creating", "role", "file", "words", "count", "outside"):
        prepare(mode)
        expect(alert).to_contain_text("未交办")
        expect(give).to_have_count(0)
    prepare("miss")
    expect(alert).to_contain_text("没有匹配")
    expect(check).to_be_enabled()
    prepare("wait")
    button("取消").click()
    expect(dialog).to_have_count(0)
    assert page.evaluate("window.calls") == ["prepare", "abort"]
    for mode in ("echo","withdraw"):
        prepare(mode)
        expect(give).to_be_visible()
        page.evaluate("window.note()")
        if mode=="echo":
            expect(give).to_be_visible()
            assert page.evaluate("window.reads")==[True,True]
            button("取消").click()
        else:
            expect(alert).to_contain_text("未交办")
            expect(give).to_have_count(0)
            assert page.evaluate("window.reads")==[True]
        assert page.evaluate("window.calls")==["prepare"]
    for action in ("window.changeIdea()", "window.dispatchEvent(new Event('blur'))"):
        prepare("normal")
        expect(give).to_be_visible()
        page.evaluate(action)
        expect(alert).to_contain_text("未交办")
        expect(give).to_have_count(0)
        assert page.evaluate("window.calls") == ["prepare"]

    for width, mode in ((320, "cancel"), (390, "normal"), (1280, "fail")):
        page.set_viewport_size(dict(width=width, height=740))
        prepare(mode)
        expect(give).to_be_visible()
        for value in ("拟修改 1 份副本，共 2 处", "保留原样", "one.md", "two.txt", "剩余 1 张",
                      "不覆盖原文件", "独立复核程序", "本人签收", "2"*64, "3"*64):
            expect(dialog).to_contain_text(value)
        expect(dialog).not_to_contain_text("沿用已有授权")
        assert dialog.evaluate("el=>el.querySelector('.sheet-body').scrollWidth<=el.clientWidth+1")
        assert give.bounding_box()["height"] >= 44
        give.dispatch_event("click", {"detail": 2})
        assert page.evaluate("window.calls") == ["prepare"]
        if mode == "cancel":
            page.keyboard.press("Escape")
            expect(dialog).to_have_count(0)
            assert page.evaluate("window.calls") == ["prepare"]
        else:
            if mode == "fail":
                give.press("Enter")
                expect(alert).to_contain_text("先从原话核对原单")
            else:
                give.dblclick()
                expect(page.get_by_role("status")).to_contain_text("正在打开工程并交办")
            expect(give).to_have_count(0)
            assert page.evaluate("window.calls") == ["prepare", "give"]


if __name__ == "__main__":
    assets = json.loads(subprocess.check_output(["node", "--input-type=module", "-e", BUILD],
                                                input=APP, text=True, cwd=ROOT))
    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(offline=True, reduced_motion="reduce")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda req: errors.append(req.method))
        page.set_content('<body style="margin:0"><main class="mv9-app" data-mode="sheet"></main></body>')
        page.add_style_tag(content=assets["css"])
        page.add_script_tag(content=assets["js"])
        exercise(page)
        assert not errors, errors
        browser.close()
    print("PASS ZM-18 本机文字交办离线弹层")

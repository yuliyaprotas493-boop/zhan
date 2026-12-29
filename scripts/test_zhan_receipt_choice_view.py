"""Offline V9 sheet test. Synthetic offers and callbacks, no server or real orders."""
import json
import shutil
import subprocess
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BUILD = r"""
import {build} from "vite";
import {resolve} from "node:path";
import {readFileSync} from "node:fs";
const entry = resolve("view-test.js"), source = readFileSync(0, "utf8");
const [{output}] = await build({
  configFile:false, publicDir:false, envFile:false, logLevel:"error",
  plugins:[{name:"sheet-test", resolveId(id){if(id===entry) return id}, load(id){if(id===entry) return source}}],
  define:{"process.env.NODE_ENV":'"production"'},
  build:{write:false, minify:false, lib:{entry,name:"Sheet",formats:["iife"]}},
});
console.log(JSON.stringify({js:output.find(x=>x.isEntry).code, css:output.find(x=>x.fileName.endsWith(".css")).source}));
"""
APP = r"""
import {createElement} from "react";
import {createRoot} from "react-dom/client";
import "./src/stage-e-genui/v9/styles/prototype-v9.css";
import "./src/stage-e-genui/v9/styles/wishes.css";
import {ProjectShelfSheet} from "./src/stage-e-genui/v9/ProjectShelfSheet";
import {discussionClient} from "./src/stage-e-genui/v9/discussions";
const root=createRoot(document.querySelector("main"));
let key=0;
window.mount=({receivePreview, available=true, fail=false})=>{
  window.calls=[];
  const source={topicId:"d-"+"1".repeat(24), revision:1, text:"保留现有查找入口。", target:"engineering"};
  const row={id:"1".repeat(64), title:"名册", orders:5, remaining:2, sources:1, assigned:false};
  const staff=member=>({member, family:"fixture-"+member, instance:member, public_key:(member==="author"?"4":"5").repeat(64)});
  const offer=creating=>Object.freeze({...source, ...row, creating, remaining:creating?row.orders:row.remaining,
    preview:"a".repeat(64), ...(receivePreview===null?{}:{receivePreview}), engineer:staff("author"), reviewer:staff("review"),
    files:[{path:"list.ts",size:1,sha256:"6".repeat(64)}]});
  let checked;
  const delegate={
    list:async()=>({items:[row],blocked:0}),
    preview:async()=>checked=offer(false), prepare:async()=>checked=offer(true),
    give:async item=>{window.calls.push(item===checked?"give":"wrong")},
    receive:available?async item=>{
      window.calls.push(item===checked?"receive":"wrong");
      if(fail) throw new Error("test interruption");
    }:undefined,
  };
  const discussions=discussionClient(()=>"unused",{});
  window.reads=[];
  const saved={id:source.topicId, revision:1, text:source.text, actionAllowed:false, status:"open",
    history:[{kind:"create",text:source.text}]};
  discussions.read=id=>new Promise((resolve,reject)=>{
    window.reads.push(id);
    window.resolveNote=extra=>extra===null ? reject(new Error("unavailable")) : resolve({...saved,...extra});
  });
  window.notify=kind=>discussions.invalidate(kind);
  const m={shelfCommission:source, discussions, closeShelf:()=>root.render(null)};
  root.render(createElement(ProjectShelfSheet,{key:++key,m,client:{mode:"personal",delegate}}));
};
"""
VALID = "b" * 64


def notices(page):
    """An event has no topic id. Only the current note can resolve the ambiguity."""
    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    def list_projects():
        page.evaluate("window.mount({receivePreview:'b'.repeat(64)})")
        expect(button("新建工程")).to_be_visible()

    def saved_again():
        page.evaluate("window.notify('notes')")
        assert page.evaluate("window.reads")==["d-"+"1"*24]
        expect(page.get_by_role("status")).to_contain_text("核对原话")

    def reply(extra):
        page.evaluate("extra=>window.resolveNote(extra)",extra)

    list_projects()
    saved_again()
    reply({})
    button("新建工程").click()
    name=page.get_by_label("项目名称")
    name.fill("不丢草稿")
    page.evaluate("window.notify('notes')")
    expect(name).not_to_be_visible()
    page.evaluate("window.dispatchEvent(new Event('blur'))")  # file picker before preparing
    reply({})
    expect(name).to_have_value("不丢草稿")
    expect(name).to_be_focused()
    assert not page.evaluate("window.calls")

    list_projects()
    saved_again()
    button("取消").click()
    reply({})
    expect(page.get_by_role("dialog")).to_have_count(0)
    assert not page.evaluate("window.calls")

    for changed in ({"revision":2},{"id":"d-"+"2"*24},{"text":"别的原话"},{"status":"paused"},
                    {"hidePreview":True},{"status":"withdrawn"},{"costSnapshot":{}},None):
        list_projects()
        button("名册").click()
        receive=button("交办并接收回件")
        expect(receive).to_be_visible()
        saved_again()
        expect(receive).not_to_be_visible()
        reply(changed)
        expect(page.locator("main")).to_contain_text("未交办")
        expect(receive).to_have_count(0)
        assert not page.evaluate("window.calls")

    list_projects()
    button("名册").click()
    expect(button("交办并接收回件")).to_be_visible()
    saved_again()
    page.evaluate("window.notify('notes'); window.notify('notes')")
    reply({})
    page.wait_for_function("window.reads.length===2")
    expect(button("交办并接收回件")).not_to_be_visible()
    reply({"revision":3})
    expect(page.locator("main")).to_contain_text("未交办")
    assert not page.evaluate("window.calls")

    for interrupt in ("window.notify()", "window.dispatchEvent(new Event('blur'))",
                      "window.dispatchEvent(new Event('pagehide'))"):
        list_projects()
        saved_again()
        page.evaluate(interrupt)
        reply({})
        expect(page.locator("main")).to_contain_text("未交办")
        expect(button("新建工程")).to_have_count(0)
        assert not page.evaluate("window.calls")


def exercise(page):
    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    def review(creating=False, **options):
        page.evaluate("options => window.mount(options)", {"receivePreview": VALID, **options})
        if creating:
            button("新建工程").click()
            page.get_by_label("项目名称").fill("名册")
            page.get_by_label("工单上限", exact=True).fill("5")
            page.get_by_label("选择源码文件").set_input_files(
                dict(name="list.ts", mimeType="text/plain", buffer=b"1"))
            for label, member, digit in (("工程作者", "author", "4"), ("独审员", "review", "5")):
                data = dict(member=member, family="fixture-"+member, instance=member, public_key=digit * 64)
                page.get_by_label(label+"公开身份").set_input_files(
                    dict(name="public.json", mimeType="application/json", buffer=json.dumps(data).encode()))
            button("核对授权范围").click()
        else:
            button("名册").click()
        old = button("授权新建并交办" if creating else "打开并交办")
        new = button("新建、交办并接收回件" if creating else "交办并接收回件")
        expect(old).to_be_visible()
        assert page.evaluate("window.calls") == []
        return old, new

    for bad in (None, "a"*64, "B"*64, "z"*64, VALID[:-1], VALID+"b", VALID+"\n", [VALID]):
        old, new = review(receivePreview=bad)
        expect(new).to_have_count(0)
        expect(page.locator("main")).to_contain_text("本次只交办")
        expect(page.locator("main")).to_contain_text("请先在工程中核对原单和人员授权")
    old, new = review(available=False)
    expect(new).to_have_count(0)
    old.click()
    assert page.evaluate("window.calls") == ["give"]

    for creating, width in ((False, 1280), (True, 320), (False, 390)):
        page.set_viewport_size(dict(width=width, height=768))
        old, new = review(creating)
        expect(new).to_be_visible()
        panel = page.get_by_role("dialog")
        content = panel.inner_text()
        for text in ("保留现有查找入口。", "list.ts", "author", "review", "4"*64, "5"*64,
                     "本批已有 0 张工单" if creating else "本批已有 3 张工单",
                     "最多共 1 张" if creating else "最多共 4 张", "签收仍由你决定", "停止续办"):
            assert text in content, text
        assert VALID not in content and "a"*64 not in content
        assert ("恢复本批旧单的收件" in content) is (not creating)
        assert panel.evaluate("el=>[el,el.querySelector('.sheet-body')].every(n=>n.scrollWidth<=n.clientWidth+1)")
        assert page.evaluate("document.activeElement.classList.contains('sheet-body')")
        for action in (old, new):
            assert action.bounding_box()["height"] >= 44
            assert action.get_attribute("aria-pressed") is None and action.get_attribute("type") == "button"
        new.dispatch_event("click", {"detail": 2})
        assert page.evaluate("window.calls") == []
        new.dblclick()
        expect(page.get_by_role("status")).to_contain_text("接收回件")
        assert page.evaluate("window.calls") == ["receive"]
        old, _ = review(creating)
        old.click()
        assert page.evaluate("window.calls") == ["give"]

    _, new = review(fail=True)
    new.press("Enter")
    expect(page.get_by_role("alert")).to_contain_text("先从原话核对原单")
    expect(page.get_by_role("alert")).to_contain_text("不要重复交办")
    expect(new).to_have_count(0)
    assert page.evaluate("window.calls") == ["receive"]
    _, new = review()
    page.evaluate("window.dispatchEvent(new Event('blur'))")
    expect(new).to_have_count(0)
    assert page.evaluate("window.calls") == []
    review()
    button("取消").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    assert page.evaluate("window.calls") == []


if __name__ == "__main__":
    assets = json.loads(subprocess.check_output(["node", "--input-type=module", "-e", BUILD],
                                                input=APP, text=True, cwd=ROOT))
    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(offline=True, reduced_motion="reduce")
        page.set_default_timeout(15000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda req: errors.append(req.method))
        page.set_content('<body style="margin:0"><main class="mv9-app" data-mode="sheet"></main></body>')
        page.add_style_tag(content=assets["css"])
        page.add_script_tag(content=assets["js"])
        notices(page)
        exercise(page)
        assert not errors, errors
        browser.close()
    print("PASS V9 离线弹层的延迟通知、原话复查、新建和已有工程、旧版凭据、双击、取消、失焦与中断，320/390/1280 像素")

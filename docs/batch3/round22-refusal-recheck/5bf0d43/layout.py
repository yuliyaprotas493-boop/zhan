"""Replay the original five Rust cases and display their reopened task details offline."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import recheck

BUILD = """
import { build } from 'vite'
const result = await build({configFile:false, logLevel:'silent', publicDir:false,
  build:{write:false, cssCodeSplit:false, rollupOptions:{input:process.argv[1], output:{format:'iife'}}}})
const js = result.output.find(x=>x.type==='chunk').code
const css = result.output.find(x=>x.fileName.endsWith('.css')).source
process.stdout.write(JSON.stringify({js,css}))
"""
MEASURE = """sheet => {
  const viewport = document.documentElement.clientWidth;
  const rect = sheet.getBoundingClientRect();
  const nodes = [document.documentElement, sheet, ...sheet.querySelectorAll('.sheet-body,.card,.card-title,.card-desc,summary,details')];
  const visible = nodes.filter(el => el.getClientRects().length);
  const over = visible.map(el => {
    const r = el.getBoundingClientRect();
    return Math.max(0, el.scrollWidth-el.clientWidth, r.right-viewport, -r.left);
  });
  return {viewport, width:Math.round(rect.width), maxHorizontalExcess:Math.ceil(Math.max(...over))};
}"""


def check(page, sample, result, bundle, width, output):
    page.set_viewport_size({"width":width, "height":844})
    page.set_content((recheck.ROOT / "stage-e-genui.html").read_text().replace(
        '<script type="module" src="/src/stage-e-genui/standalone.tsx"></script>', ""))
    page.add_style_tag(content=bundle["css"])
    page.evaluate("sample => { window.sample = sample }", sample)
    page.add_script_tag(content=bundle["js"])
    page.locator(".mv9-task-section article").dblclick()
    sheet = page.get_by_role("dialog", name="详情")
    stop = sheet.get_by_role("status")
    reason = sample["view"]["projectDelivery"]["stopReason"]
    expect(stop).to_have_text(reason)
    expect(stop).to_be_in_viewport()
    expect(sheet.locator("button")).to_have_count(0)
    sheet.locator(".order-records summary").click()
    expect(sheet.locator(".order-records[open]")).to_be_visible()
    expect(sheet.get_by_text("回执 " + str(result["runtimeFiles"]), exact=True)).to_be_visible()
    page.evaluate("document.fonts.ready")
    page.wait_for_function("document.getAnimations().every(a=>a.playState!=='running' || a.effect.getTiming().iterations===Infinity)")
    dimensions = sheet.evaluate(MEASURE)
    assert dimensions["maxHorizontalExcess"] == 0 and dimensions["viewport"] == width, dimensions
    body = " ".join(sheet.inner_text().split())
    assert reason in body and sample["view"]["costLabel"] in body
    if result["status"] == "needs_reconcile":
        assert "不会自动重做" in body and "费用未知" in body and "待处理 1" in body
    else:
        assert "不会自动重试" in body and "本机资源不足" in body
    if output:
        page.screenshot(path=output/f"{result['case']}-{width}.png", animations="disabled")
    return dimensions


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--images", type=Path, help="Optional new directory for local test screenshots")
    args = parser.parse_args()
    if args.images:
        args.images.mkdir()
    bundle = json.loads(subprocess.check_output(
        ["node", "--input-type=module", "-e", BUILD, HERE/"entry.tsx"], cwd=recheck.ROOT))
    samples = {}
    original = recheck.observe

    def observe(t, name):
        result = original(t, name)
        view = t.host.view(t.gid)
        samples[name] = dict(workspaces=t.wb.list_goals(), view=view)
        assert result["detailCount"] == view["runtime"]["receiptCount"] == result["runtimeFiles"]
        assert view["executionFacts"]["receiptCount"] == result["detailCount"]
        return result

    recheck.observe = observe
    cases = []
    for name in ("process_limit", "concurrency_limit", "mixed", "lost", "upgrade"):
        with TemporaryDirectory() as tmp:
            cases.append(recheck.run(name, Path(tmp)))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
        try:
            for result in cases:
                result["chromium"] = browser.version
                result["layouts"] = []
                for width in (320,1280):
                    page = browser.new_page(offline=True, is_mobile=width<800, has_touch=width<800)
                    page.set_default_timeout(5500)
                    outbound = []
                    page.route("**/*", lambda route: (outbound.append(True), route.abort()))
                    try:
                        sizes = check(page, samples[result["case"]], result, bundle, width, args.images)
                        result["layouts"].append(sizes)
                        assert not outbound
                    finally:
                        page.close()
        finally:
            browser.close()
    print(json.dumps(cases, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

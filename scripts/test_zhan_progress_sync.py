"""Exercise progress on a trusted, local trial ZIP with fresh practice files.

python -B scripts/test_zhan_progress_sync.py --zip /path/to/zhan-local.zip

850ff07 fails the first list assertion. We defer the real SSE timer to the
submit/read boundary, without replacing any response or generating events.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

from test_zhan_claimed import button, enter
from test_zhan_local_kit import connect, serve


# Delay the existing 300 ms change callback until the post-submit GET starts,
# before React commits. Fail if the original timer never fired.
OVERLAP = """() => {
    const schedule = window.setTimeout, request = window.fetch;
    let submit = false, signal;
    const ready = new Promise(resolve => { signal = resolve; });
    window.setTimeout = (fn, delay, ...args) => {
        if (delay !== 300) return schedule(fn, delay, ...args);
        window.setTimeout = schedule;
        return schedule(() => signal(() => fn(...args)), delay);
    };
    window.fetch = async (path, options) => {
        if (submit && path === '/api/stage-e/workspaces') {
            window.fetch = request;
            window.progressOverlap = true;
            queueMicrotask(submit);
        }
        const response = await request(path, options);
        if (path === '/api/stage-e/goals' && response.ok) {
            submit = await Promise.race([ready, new Promise(resolve => schedule(resolve, 4000))]);
        }
        return response;
    };
}"""

DUPLICATES = "查找内容相同的文件"
INVENTORY = "生成项目文件校验清单"


def submit(page, title):
    enter(page, title)
    page.evaluate(OVERLAP)
    with page.expect_response(lambda r: r.url.endswith("/goals") and r.request.method == "POST") as sent:
        button(page, "开始办理").click()
    result = sent.value.json()
    assert sent.value.ok and result["status"] == "awaiting_review"
    assert result["runtime"]["receiptCount"] == result["projectDelivery"]["work"]["checked"] == 3
    expect(page.locator(".wish-form")).to_be_hidden()
    expect(page.get_by_role("article").filter(has_text=title)).to_be_visible()
    assert page.evaluate("window.progressOverlap"), "未触发推送与提交重叠的时序"
    return result["id"]


def check(browser, url, key):
    page, blocked = connect(browser, url, key, 360)
    page.reload()
    expect(button(page, "说说我的想法")).to_be_visible()
    paths, writes, errors = [], [], []
    page.on("pageerror", lambda exc: errors.append(type(exc).__name__))
    page.on("request", lambda req: (writes if req.method == "POST" else paths).append(urlsplit(req.url).path))
    first = submit(page, DUPLICATES)
    progress = page.locator(".order-progress")
    line = "3 份材料已校验，尚未汇总重复项。演练未连接独审员，停在待审。"
    try:
        expect(progress).to_contain_text(line, timeout=4500)
        expect(progress).to_contain_text("交付进度 40%")
    finally:
        reads = paths.count("/api/stage-e/workspaces/" + first)
        print(f"提交响应待审，3 份回执。主动打开任务之前，已发起 {reads} 次目标详情读取。")
    assert reads
    page.reload()
    expect(progress).to_contain_text(line)
    page.set_viewport_size({"width": 1280, "height": 800})
    second = submit(page, INVENTORY)
    assert second != first
    expect(progress).to_contain_text(INVENTORY)
    expect(progress).to_contain_text("尚未生成校验清单")
    page.reload()
    tasks = page.get_by_role("article")
    expect(tasks.filter(has_text=INVENTORY)).to_be_visible()
    expect(progress).to_have_count(0)  # no implicit choice between two orders

    # Hold a genuine first-order response until the second order has opened.
    page.evaluate("""path => {
        const request = window.fetch;
        window.fetch = async (...args) => {
            const response = await request(...args);
            if (args[0] === path) {
                window.fetch = request;
                await new Promise(resolve => { window.finishRead = resolve; });
            }
            return response;
        };
    }""", "/api/stage-e/workspaces/" + first)
    tasks.filter(has_text=DUPLICATES).click()
    page.wait_for_function("typeof window.finishRead === 'function'")
    tasks.filter(has_text=INVENTORY).click()
    expect(progress).to_contain_text(INVENTORY)
    page.evaluate("window.finishRead()")
    page.wait_for_timeout(500)
    expect(progress).to_contain_text(INVENTORY)
    tasks.filter(has_text=DUPLICATES).dblclick()
    expect(page.get_by_text("已核对材料 3/3 份")).to_be_visible()
    expect(page.get_by_role("heading", name="等待独立审核")).to_be_visible()
    page.keyboard.press("Escape")
    expect(progress).to_contain_text(DUPLICATES)
    assert not blocked and not errors and writes.count("/api/stage-e/goals") == 2
    assert set(writes) <= {"/api/stage-e/goals", "/api/stage-e/intent-preview"}
    button(page, "菜单与对话").click()
    with page.expect_response(lambda r: r.url.endswith("/session")) as ended:
        button(page, "断开连接").click()
    assert ended.value.ok
    page.reload()
    expect(button(page, "连接本机工作台")).to_be_visible()
    expect(progress).to_have_count(0)
    expect(tasks.filter(has_text=DUPLICATES)).to_have_count(0)
    assert not blocked and not errors
    page.close()
    return {first, second}


def run(kit, python, chromium):
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp)
        with ZipFile(kit) as archive:
            archive.extractall(root)
        print("本地包 SHA-256", sha256(kit.read_bytes()).hexdigest())
        browser = pw.chromium.launch(executable_path=chromium, args=["--disable-background-networking"])
        try:
            with serve(root, python) as (url, key):
                ids = check(browser, url, key)
        finally:
            browser.close()
        work = root / "demo/work"
        records = [json.loads(p.read_bytes()) for p in work.glob("goals/*/meta.json")]
        assert len(records) == 2 and {row["goalId"] for row in records} == ids
        assert all(row["status"] == "awaiting_review" and not row["modelCalls"] for row in records)
        assert not list(work.glob("goals/*/acceptance.json"))
        print("单任务刷新恢复、双任务切换、旧响应迟到和断开后重载检查通过。两项均停在待审。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", required=True, type=Path)
    parser.add_argument("--python", default="/usr/bin/python3")
    parser.add_argument("--chromium", default="/usr/bin/chromium")
    args = parser.parse_args()
    run(args.zip, args.python, args.chromium)

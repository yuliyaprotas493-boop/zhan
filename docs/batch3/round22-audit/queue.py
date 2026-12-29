"""Isolated Chromium checks for the 7e01690 trial. No inference, approvals or acceptance."""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from test_zhan_local_kit import connect

WISH = "请把页面上的新建按钮改成新建便签，避免和别的操作混淆。"
SAMPLE = 'export const label = "新建";\n'
REVISIONS = ("7e01690", "6eea0b2")


@contextmanager
def hold(engine):
    # 7e01690 takes an exclusive flock on this directory before every inference.
    # Never wait for a busy engine. Keep our shared lock until after server shutdown.
    fd = os.open(engine, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


@contextmanager
def serve(kit, engine, reviewer, root):
    sources = root / "source"
    sources.mkdir()
    (sources / "note.ts").write_text(SAMPLE)
    demo = root / "demo"
    args = [sys.executable, "-BI", str(kit / "start.py"), "--develop", str(engine),
            "--port", "0", "--data", str(demo), "--reviewer", str(reviewer),
            "--sample-dir", str(sources)]
    env = dict(PATH="/usr/bin:/bin", HOME=str(root), TMPDIR=str(root), LANG="C.UTF-8")
    proc = subprocess.Popen(args, cwd=kit, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    try:
        assert select.select([proc.stdout], [], [], 60)[0]
        line = proc.stdout.readline()
        assert line.startswith("http://127.0.0.1:"), "trial failed to start"
        yield line.split()[0], json.loads((demo / "work/.owner").read_bytes())
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise
        assert proc.returncode == 0, proc.returncode


def click(page, name):
    page.get_by_role("button", name=name, exact=True).first.click()


def visible(page, text):
    expect(page.get_by_text(text, exact=True).first).to_be_visible(timeout=7000)


def events(work):
    return {p.parent.name for p in (work / "goals").glob("g-*/mandate.json")}


def exercise(browser, work, url, key):
    blocked = []

    def tab(width):
        page, other = connect(browser, url, key, width)
        blocked.append(other)
        return page

    a, b = tab(1366), tab(390)
    for page in (a, b):
        click(page, "说说我的想法")
        page.locator("textarea").fill(WISH)
    click(a, "交给绽")
    visible(a, WISH)
    click(b, "交给绽")
    visible(b, "查看分工与进度")
    click(a, "查看分工与进度")
    click(b, "查看分工与进度")
    first = events(work)
    assert len(first) == 1
    print("Two prepared owner pages 1366/390, same mandate", sorted(first))
    click(a, "暂停派工")
    visible(b, "继续办理")
    a.close()
    a = tab(1366)
    visible(a, "已暂停派工。")
    click(a, "查看分工与进度")
    click(b, "继续办理")
    visible(a, "暂停派工")
    assert events(work) == first
    print("Pause synchronized, still paused on reconnect, resume synchronized")

    roster = tab(1366)
    roster.get_by_label("菜单与对话").click()
    click(roster, "成员名册")
    roster.get_by_role("button", name="首席工程师").first.click()
    click(roster, "解除任命")
    click(roster, "确认解除任命")
    stopped = re.compile("原任务停止派工|任务已停止派工")
    expect(a.get_by_text(stopped).first).to_be_visible(timeout=7000)
    assert not a.get_by_role("button", name="继续办理").count()
    click(roster, "任命")
    roster.locator("select").select_option(label="首席工程师")
    click(roster, "确认任命")
    visible(roster, "现任首席工程师")
    other = tab(1366)
    visible(other, WISH)
    expect(other.get_by_text(stopped).first).to_be_visible(timeout=7000)
    print("New term, original task:", other.locator("body").inner_text().splitlines()[3:7])
    other.get_by_text("记一件事…", exact=True).first.click()
    other.locator("textarea").fill(WISH)
    click(other, "交给绽")
    visible(other, "2 项")
    click(other, "查看分工与进度")
    visible(other, "暂停派工")
    new = events(work)
    assert first < new and len(new) == 2
    print("Explicit new submission after appointment:", sorted(new - first))

    codes = []
    other.on("response", lambda resp: codes.append(resp.status) if resp.request.method == "POST" else None)
    (work / "DEVELOPMENT_REVOKED").touch(exist_ok=False)
    other.wait_for_timeout(6500)
    stale = other.get_by_role("button", name="暂停派工").is_visible()
    for label, page in (("original", a), ("second", b), ("opened", other)):
        body = page.locator("body").inner_text()
        assert key not in body
        print(label, "6.5s after revocation, wish visible:", WISH in body, body[:110].splitlines())
    print("6.5s after revocation, old control still visible:", stale)
    if stale:
        click(other, "暂停派工")
        other.wait_for_timeout(900)
        print("Attempt after revocation:", codes, other.locator("body").inner_text()[:100].splitlines())
        assert codes and all(code == 403 for code in codes)
    assert events(work) == new and not any(blocked)
    browser.close()
    return stale


def run(path, engine, reviewer):
    os.umask(0o077)
    with TemporaryDirectory(dir=Path(__file__).parent) as tmp:
        root = Path(tmp).resolve()
        kit = root / "zhan-local"
        shutil.copytree(path, kit)
        manifest = (kit / "manifest.json").read_bytes()
        revision = json.loads(manifest)["revision"]
        assert revision.startswith(REVISIONS)
        print("Trial", revision, "manifest SHA256", sha256(manifest).hexdigest())
        os.environ["TMPDIR"] = str(root)
        work = root / "demo/work"
        with hold(engine), serve(kit, engine, reviewer, root) as (url, key), sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path="/usr/bin/chromium", headless=True)
            print("Chromium", browser.version, "local only, engine directory shared lock held")
            stale = exercise(browser, work, url, key)
        assert not list(work.glob("goals/g-*/proposal-*"))
        assert not list(work.glob("private/trial-requests/*"))
        assert (root / "source/note.ts").read_text() == SAMPLE
        print("No proposal or trial request, source unchanged")
        if stale:
            print("UI finding: stale dispatch status after revocation")


if __name__ == "__main__" and __debug__:
    run(*(Path(p).resolve() for p in sys.argv[1:]))

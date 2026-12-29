"""Run the unchanged field check in a new, disposable Linux project."""
from contextlib import contextmanager
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[4] / "scripts"))
from test_zhan_project_kit import connected, run, serve


@contextmanager
def session(kit, width=1280, height=844):
    if not __debug__:
        raise RuntimeError("Assertions required")
    app = kit / "start.py"
    info = run(app, "check")
    assert info["mode"] == "linux-project-v1"
    print("revision", info["revision"], "manifest", info["manifestSha256"], flush=True)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        base = Path(tmp)
        source = base / "source"
        source.mkdir()
        (source / "note.txt").write_text("浏览器测试用空项目\n", encoding="utf-8")
        public = {}
        for role in ("engineer", "reviewer"):
            public[role] = run(app, "identity", "--role", role, "--member", "fixture-" + role,
                               "--family", "test-" + role, "--home", base / role)["public"]
        data = base / "data"
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium",
                                     args=["--disable-background-networking"])
        print("Chromium", browser.version, width, height, flush=True)
        with serve(app, data, "--source", source, "--engineer", public["engineer"],
                   "--reviewer", public["reviewer"]) as link, connected(browser, link, width) as (page, posts):
            if height != 844:
                page.set_viewport_size(dict(width=width, height=height))
            page.set_default_timeout(4000)
            # connected permits each write once. Allow two local discussion saves
            # here and leave the original guard in place for every other request.
            endpoint = "http://" + urlsplit(link).netloc + "/api/stage-e/deliberations"
            attempts = []
            saved = []

            def discussion(route):
                if route.request.method == "POST" and len(attempts) < 2:
                    attempts.append("discussion")
                    return route.continue_()
                return route.fallback()

            def record(response):
                if response.url == endpoint and response.request.method == "POST":
                    saved.append(response)

            page.route(endpoint, discussion)
            page.on("response", record)
            try:
                yield page
            finally:
                print("讨论保存", [r.status for r in saved], "其他写入", posts, flush=True)
                assert posts == ["launch"] and len(saved) == len(attempts) == 2
                assert all(r.ok and r.json()["actionAllowed"] is False for r in saved)
                assert not run(app, "orders", "--data", data)["goals"]
        browser.close()


if __name__ == "__main__":
    frozen = HERE / "frozen"
    subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=frozen, check=True)
    sys.path.insert(0, str(frozen))
    import localui
    localui.session = session
    runpy.run_path(str(frozen / "check.py"), run_name="__main__")

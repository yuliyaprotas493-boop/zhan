"""Run the old package until both external identities are missing. No proxies for either role."""
import argparse
import json
import os
from pathlib import Path
from subprocess import check_output
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright, expect

from cases import ROOT, digest, guide, reserved

sys.path.insert(0, str(ROOT / "scripts"))
from test_zhan_personal_start import desktop
from test_zhan_project_switch import LocalPage, button, API, SHELF


def begin(watch, case):
    p = watch.page
    watch.allow.append("deliberations")
    button(p, "说说我的想法").click()
    p.locator("textarea:visible").fill(case.wish)
    with p.expect_response("**" + API + "deliberations") as saved:
        button(p, "仅讨论").click()
    assert saved.value.ok and saved.value.json()["actionAllowed"] is False
    expect(p.locator(".discussion")).to_contain_text(case.wish)
    assert watch.posts == ["launch", "deliberations"] and not watch.reads
    with p.expect_response("**" + SHELF) as shelf:
        p.locator(".discussion").get_by_role("button", name="工程项目", exact=True).click()
    assert shelf.value.ok and shelf.value.json()["items"] == []
    button(p, "新建工程").click()


def select(p, case, source):
    p.get_by_label("项目名称", exact=True).fill(case.title)
    expect(p.get_by_label("工单上限", exact=True)).to_have_value("1")
    chooser = p.get_by_label("选择源码目录", exact=True)
    chooser.set_input_files(source)
    picked = chooser.evaluate("""el=>Array.from(el.files, file=>
        [file.webkitRelativePath.split('/').slice(1).join('/'), file.size])""")
    assert sorted(picked) == sorted([k, len(v)] for k, v in case.originals.items())
    return sorted(picked)


def observe(watch, case, source, row):
    begin(watch, case)
    p = watch.page
    row["selected"] = select(p, case, source)
    for role in ("工程作者公开身份", "独审员公开身份"):
        expect(p.get_by_label(role, exact=True)).to_have_value("")
    button(p, "核对授权范围").click()
    alert = p.get_by_role("alert").first
    expect(alert).to_be_visible()
    row["alert"] = alert.inner_text()
    row["form"] = p.locator("body").inner_text().splitlines()
    row["posts"] = watch.posts
    row["failures"] = watch.failures
    assert "工程作者" in row["alert"] and "公开身份" in row["alert"]
    assert row["posts"] == ["launch", "deliberations"] and not watch.failures
    expect(button(p, "授权并新建工程")).not_to_be_visible()
    button(p, "取消").click()
    button(p, "返回").click()
    expect(p.locator(".discussion")).to_contain_text(case.wish)
    row["discussionRetained"] = True
    with p.expect_response("**" + SHELF) as shelf:
        button(p, "工程项目").click()
    row["shelf"] = shelf.value.json()
    assert row["shelf"] == {"items": [], "blocked": 0}
    assert watch.posts == ["launch", "deliberations"] and not watch.failures


def run(app, dest, hidden):
    assert not sys.flags.optimize
    os.umask(0o077)
    result = {"manifest": digest((app.parent / "manifest.json").read_bytes()), "runs": []}
    public = guide()
    assert (app.parent / "README.md").read_bytes() == public.originals["README.md"]
    case = reserved(hidden) if hidden else public
    result["case"] = digest(hidden.read_bytes()) if hidden else "guide.json"
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp)
        env = {"HOME": tmp, "TMPDIR": tmp, "PATH": os.defpath, "LANG": "C.UTF-8"}
        checked = json.loads(check_output([sys.executable, "-IB", app, "check"], env=env, cwd=root))
        result["revision"] = checked["revision"]
        assert checked["revision"] == "09b61bf7e4e8425b067b0b855321beb1bdca6f79"
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", env=env,
                                     args=["--disable-background-networking"])
        result["browser"] = browser.version
        try:
            for width in (390, 1280):
                home = root / str(width)
                home.mkdir()
                source = home / "project"
                case.prepare(source)
                row = {"width": width}
                result["runs"].append(row)
                with desktop(app, home, row, cold=False, default_data=True) as link:
                    page = browser.new_page(viewport=dict(width=width, height=844), has_touch=width<800,
                                            is_mobile=width<800, service_workers="block")
                    try:
                        watch = LocalPage(page, link)
                        observe(watch, case, source, row)
                    finally:
                        page.close()
                assert row["exit"] == 0
                case.check_tree(source)
                row["sourceIntact"] = True
                assert not list((home / ".local/share/zhan").glob("zhan-projects-*"))
                print(width, row["alert"], flush=True)
        finally:
            browser.close()
    with dest.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--reserved", type=Path)
    args = parser.parse_args()
    run(args.app.resolve(strict=True), args.dest, args.reserved)

"""ZM-08 installed Chromium baseline. No direct dispatch, owner acceptance or reuse."""
import argparse
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "docs/batch3/maintenance/ZM-08/acceptance"
sys.path.insert(0, str(HERE.parents[1] / "ZM-06/acceptance"))
from candidate import API, SHELF, button, create, downloads, read_report, session
from cases import Case, compare, digest

BASE = "fc65a175b62634428557e790675e2099ddd9b83a84aa909de0fd62c0c8c208e7"
SPEC = json.loads((HERE / "materials.json").read_bytes())


def materials():
    old, new = SPEC["before"].encode(), SPEC["after"].encode()
    originals, expected, matches = {}, {}, {}
    for name, meta in SPEC["files"].items():
        raw = subprocess.check_output(["git", "show", SPEC["revision"] + ":" + meta["path"]], cwd=ROOT)
        assert digest(raw) == meta["original"] and len(raw) == meta["size"]
        assert raw.count(old) == len(meta["offsets"])
        assert [1 + raw[:i].count(b"\n") for i in meta["offsets"]] == meta["lines"]
        result = raw
        for i in reversed(meta["offsets"]):
            assert raw[i:i + len(old)] == old
            result = result[:i] + new + result[i + len(old):]
        assert digest(result) == meta["expected"] and len(result) == meta["sizeAfter"]
        originals[name], expected[name] = raw, result
        if meta["offsets"]:
            matches[name] = len(meta["offsets"])
    assert matches == {"README.md": 1}
    return Case(SPEC["title"], SPEC["wish"], originals, expected, matches)


def select_idea(w, case, row, *, issued=None):
    """Select through the real intake picker. On the second visit only open the existing task."""
    p = w.page
    if issued:
        button(p, "记一件事").click()
    with p.expect_response("**" + API + "personal-intake") as listing:
        button(p, "从个人空间选择").click()
    item, = listing.value.json()["items"]
    ref = item["ref"]
    assert re.fullmatch("[a-f0-9]{64}", ref)
    path = "**" + API + "personal-intake/" + ref
    dialog = p.get_by_role("dialog", name="从个人空间选择")
    with p.expect_response(path, timeout=90000) as preview:
        dialog.get_by_role("button", name=re.compile(re.escape(item["title"]))).click()
    assert preview.value.ok
    body = preview.value.json()
    assert body["text"] == case.wish and sorted(body["paths"]) == sorted(case.originals)
    assert body.get("goalId") == issued and item.get("goalId") == issued
    assert w.posts == ["launch"]
    if issued:
        assert body["remaining"] == 0 and not body.get("changedSinceOrder")
        expect(button(p, "查看任务")).to_be_visible()
        expect(button(p, "交办这句话")).to_have_count(0)
        row["existing"] = dialog.inner_text().splitlines()
        button(p, "查看任务").click()
        expect(button(p, "返回工作台")).to_be_visible(timeout=90000)
        row["existingTask"] = p.locator("body").inner_text().splitlines()
        assert case.wish in row["existingTask"] and w.posts == ["launch"]
        return issued
    assert body["remaining"] == 1
    assert body["textPlan"] == dict(before=SPEC["before"], after=SPEC["after"], matches=case.matches)
    expect(button(p, "交办这句话")).to_be_visible()
    row["confirmation"] = dialog.inner_text().splitlines()
    row["plan"] = body["textPlan"]
    w.allow.append(ref)
    with p.expect_response(path, timeout=120000) as reply:
        button(p, "交办这句话").click()
    assert reply.value.ok and reply.value.request.post_data_json == {"preview": body["preview"]}
    gid = reply.value.json()["id"]
    assert re.fullmatch("g-[a-f0-9]{10}", gid) and w.posts == ["launch", ref]
    expect(button(p, "返回工作台")).to_be_visible(timeout=90000)
    row["task"] = p.locator("body").inner_text().splitlines()
    button(p, "返回工作台").click()
    return gid


def continue_work(w, stage, row):
    p = w.page
    button(p, "菜单与对话").click()
    with p.expect_response("**" + SHELF + "/continuation", timeout=120000) as response:
        button(p, "返回个人空间").click()
    offer = response.value.json()["offer"]
    assert offer["orders"] == offer["unfinished"] == 1
    expect(button(p, "返回并继续办理")).to_be_visible()
    row["returnDialog"] = p.get_by_role("dialog", name="返回个人空间").inner_text().splitlines()
    row["order"] = digest((stage / "order-1.json").read_bytes())
    row["beforeReturn"] = sorted(f.name for f in stage.glob("*.json"))
    assert "verification-report.json" not in row["beforeReturn"]
    previous = w.origin
    w.allow.append("continue")
    w.switch = True
    with p.expect_response("**" + API + "launch", timeout=210000) as launch:
        with p.expect_response("**" + SHELF + "/continue", timeout=190000) as sent:
            button(p, "返回并继续办理").click()
        assert sent.value.ok
    body = sent.value.request.post_data_json
    assert set(body) == {"session", "preview"} and body["preview"] == offer["preview"]
    assert launch.value.ok and w.posts == ["launch"] and not w.failures
    assert w.origin == urlsplit(launch.value.url).netloc and w.origin != previous and "#" not in p.url
    with socket.socket() as sock:
        sock.settimeout(1)
        assert sock.connect_ex(("127.0.0.1", int(previous.split(":")[1]))) != 0
    w.allow.clear()
    expect(button(p, "工程项目")).to_be_visible(timeout=60000)
    print("Back in personal space", flush=True)


def old_idea(p, case, sample, gid):
    card = p.locator(".mv9-task-section .wish-row").filter(has_text=case.wish)
    expect(card).to_have_count(1, timeout=60000)
    sample["home"] = p.locator("body").inner_text().splitlines()
    assert "还在考虑（1）" in sample["home"]
    if card.get_attribute("aria-expanded") == "false":
        card.click()
    expect(button(p, "查看讨论")).to_be_visible()
    sample["expanded"] = card.inner_text().splitlines()
    button(p, "查看讨论").click()
    discussion = p.locator(".discussion")
    expect(discussion).to_contain_text(case.wish, timeout=60000)
    expect(button(discussion, "工程项目")).to_be_visible()
    sample["discussion"] = discussion.inner_text().splitlines()
    sample["controls"] = discussion.get_by_role("button").all_inner_texts()
    visible = "\n".join(sample["home"] + sample["expanded"] + sample["discussion"])
    assert "请到对应的工程查看原单" in visible
    assert all(s not in visible for s in (case.title, gid, "已有工单", "有回件", "查看任务"))
    assert "工程项目" in sample["controls"]
    return discussion


def old_route(w, stage, case, view, row):
    """Observe the same note both while work is active and after the project has a return."""
    p = w.page
    row["working"] = {}
    discussion = old_idea(p, case, row["working"], stage.name)
    with p.expect_response("**" + SHELF + "/continuations", timeout=150000) as response:
        button(discussion, "工程项目").click()
    listing = response.value.json()
    item, = listing["items"]
    assert item["id"] == view["id"] and item["phase"] in ("queued", "working")
    assert item["returned"] == 0 and item["orders"] == 1
    panel = p.get_by_role("dialog", name="工程项目", exact=True)
    card = panel.get_by_role("article", name=case.title, exact=True)
    expect(card).to_contain_text("已有 0 张回件", timeout=60000)
    row["working"]["shelf"] = panel.inner_text().splitlines()
    print("Original note still considering, project active", flush=True)
    start = monotonic()
    expect(card).to_contain_text("已有 1 张回件", timeout=540000)
    row["deliveryMs"] = round(1000 * (monotonic() - start))
    row["ready"] = {"shelf": panel.inner_text().splitlines()}
    assert "有回件，请打开工程核对" in row["ready"]["shelf"]
    assert stage.name not in panel.inner_text() and case.wish not in panel.inner_text()
    report = json.loads((stage / "verification-report.json").read_bytes())
    assert report["verdict"] == "PASS" and report["automaticDeliveryCheck"] is True
    assert w.posts == ["launch"] and not (stage / "acceptance.json").exists()
    button(panel, "返回").click()
    expect(p.locator(".discussion")).to_contain_text(case.wish)
    button(p, "返回工作台").click()
    # Reopen the note after an actual reload to rule out a stale screen.
    p.reload()
    discussion = old_idea(p, case, row["ready"], stage.name)
    print("Original note still considering after delivery and reload", flush=True)
    button(discussion, "工程项目").click()
    expect(card).to_contain_text("已有 1 张回件", timeout=60000)
    with p.expect_response("**" + SHELF + "/" + view["id"], timeout=160000) as remaining:
        button(card, case.title).click()
    current = remaining.value.json()
    assert all(current[k] == view[k] for k in ("engineer", "reviewer", "files", "id", "orders", "title"))
    assert current["remaining"] == 0 and w.posts == ["launch"]
    row["remaining"] = current["remaining"]
    assert w.change("确认打开工程", "reopen") == dict(id=view["id"], preview=current["preview"])
    assert select_idea(w, case, row, issued=stage.name) == stage.name


def exercise(app, browser, home, cli, case, row):
    source = home / "project"
    case.prepare(source)
    with session(app, home, browser, row["first"], 1280) as w:
        view = create(w, case, source, row)
        project, = (home / ".local/share/zhan").glob("zhan-projects-*/" + view["id"] + "/project")
        row["before"] = cli("orders", "--data", project)
        assert row["before"] == dict(limit=1, goals=[])
        gid = row["goal"] = select_idea(w, case, row)
        stage = project / "work/goals" / gid
        continue_work(w, stage, row)
        old_route(w, stage, case, view, row)
        w.page.reload()
        expect(w.page.get_by_text("任务", exact=True).first).to_be_visible(timeout=60000)
        w.allow.extend(("trial-copy", "archive", "proof"))
        downloads(w.page, gid, home, row)
        assert w.posts == ["launch", "trial-copy", "archive", "proof"]
        row["downloads"] = {name: digest((home / name).read_bytes())
                            for name in ("trial.zip", "changes.zip", "proof.zip")}
    row["end"] = cli("orders", "--data", project)
    assert row["end"] == dict(limit=1, goals=[dict(goal=gid, stage="completed")])
    assert digest((stage / "order-1.json").read_bytes()) == row["order"]
    assert sorted(stage.glob("order-*.json")) == [stage / "order-1.json"]
    reviewer = home / "reviewer-public.json"
    reviewer.write_text(json.dumps(view["reviewer"]))
    result = cli("verify", "--packet", home / "proof.zip", "--reviewer", reviewer)
    assert result["goal"] == gid and result["package"] == row["downloads"]["changes.zip"]
    assert result["trial"] == json.loads((stage / "trial-1.json").read_bytes())
    row["report"] = read_report(home / "proof.zip", gid, case, view, row)
    compare(case, home / "trial.zip", row["report"])
    with ZipFile(home / "proof.zip") as z:
        assert "modelReview" not in json.loads(z.read("evidence.json"))
    for root in (source, project / "samples", project.parent / "reference/samples"):
        case.check_tree(root)
    assert not (stage / "acceptance.json").exists()
    row.update(ownerAccepted=False, sourcesIntact=True, trialEqual=True)


def main():
    if sys.flags.optimize:
        raise RuntimeError("Enable assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    if args.out.exists():
        raise FileExistsError(args.out)
    app = args.app.resolve()
    archive, = app.parent.parent.glob("*.zip")
    assert digest(archive.read_bytes()) == BASE
    with ZipFile(archive) as z:
        for member in z.infolist():
            if not member.is_dir():
                assert (app.parent.parent / member.filename).read_bytes() == z.read(member)
    case = materials()
    assert (app.parent / "README.md").read_bytes() == case.originals["README.md"]
    row = dict(package=BASE, manifest=digest((app.parent / "manifest.json").read_bytes()),
               materials=digest((HERE / "materials.json").read_bytes()), first={})
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        home = Path(tmp)
        env = dict(HOME=tmp, TMPDIR=tmp, PATH=os.defpath, LANG="C.UTF-8")

        def cli(*options):
            r = subprocess.run([sys.executable, "-IB", app, *options], cwd=home, env=env,
                               capture_output=True, timeout=180)
            assert r.returncode == 0, (options[0], r.returncode)
            return json.loads(r.stdout)

        row["revision"] = cli("check")["revision"]
        assert row["revision"] == SPEC["revision"]
        browser = pw.chromium.launch(executable_path="/usr/bin/chromium", env=env,
                                     args=["--disable-background-networking"])
        row["browser"] = browser.version
        try:
            exercise(app, browser, home, cli, case, row)
        except Exception as exc:
            row["interrupted"] = type(exc).__name__
            with args.out.with_suffix(".partial.json").open("x", encoding="utf-8") as out:
                json.dump(row, out, ensure_ascii=False, indent=2)
                out.write("\n")
            raise
        finally:
            browser.close()
    with args.out.open("x", encoding="utf-8") as out:
        json.dump(row, out, ensure_ascii=False, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()

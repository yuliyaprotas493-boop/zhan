"""Leave the first owner's preview in its tab through shutdown. Recheck the same wish on desktop."""
from pathlib import Path
import argparse

from candidate import (LocalPage, await_delivery, button, create, desktop, downloads, guide,
                       issue, prepare_issue, record_screen, resume, run_case, session, verify, digest)


def try_old(w, old, row):
    # Only use the UI in its own tab. Never transplant credentials or replay a request.
    p = w.page
    p.bring_to_front()
    p.wait_for_timeout(1200)
    record_screen(p, row, "expiredBefore")
    submit = button(p, "交办这句话")
    row["staleButtonActive"] = submit.is_visible() and submit.is_enabled()
    if row["staleButtonActive"]:
        w.allow.append(old["ref"])
        submit.click()
        p.wait_for_timeout(3500)
    record_screen(p, row, "expiredAfter")
    row["staleAttempts"] = w.posts.count(old["ref"])
    assert not w.failures
    p.close()


def exercise(app, home, browser, cli, case, row, interrupt):
    assert not interrupt
    source = home / "project"
    case.prepare(source)
    with desktop(app, home, row["first"], cold=False, default_data=True) as link:
        stale = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True,
                                 has_touch=True, service_workers="block")
        w = LocalPage(stale, link)
        first = create(w, case, source, row["first"])
        old = prepare_issue(w, case, row["first"])
        assert not w.failures and w.posts == ["launch"]
    assert row["first"]["exit"] == 0
    project, = (home / ".local/share/zhan").glob("zhan-projects-*/" + first["id"] + "/project")
    with session(app, home, browser, row["restart"], 1280) as live:
        resume(live, first, available=1)
        assert live.origin != w.origin
        row["separateOrigins"] = True
        try_old(w, old, row)
        row["beforeNewConfirmation"] = cli("orders", "--data", project)
        assert row["beforeNewConfirmation"] == dict(limit=1, goals=[])
        live.page.bring_to_front()
        fresh = prepare_issue(live, case, row["restart"])
        assert fresh["preview"] != old["preview"]
        row["previewChanged"] = True
        gid = issue(live, case, row, prepared=fresh)
        assert not browser.contexts
        stage = project / "work/goals" / gid
        await_delivery(stage, row)
        assert not browser.contexts
        row["closedPage"] = True
    row["completed"] = cli("orders", "--data", project)
    assert len(row["completed"]["goals"]) == 1 and row["completed"]["goals"][0]["goal"] == gid
    row["downloadSession"] = {}
    with session(app, home, browser, row["downloadSession"], 1280) as live:
        resume(live, first, available=0)
        live.allow.extend(("trial-copy", "archive", "proof"))
        downloads(live.page, gid, home, row)
        assert live.posts == ["launch", "trial-copy", "archive", "proof"]
        row["downloads"] = {f: digest((home / f).read_bytes()) for f in
                            ("proof.zip", "changes.zip", "trial.zip")}
    verify(home, case, cli, gid, first, row)
    case.check_tree(source)
    assert not (stage / "acceptance.json").exists()
    row.update(ownerAccepted=False, sourceIntact=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("archive_sha256")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run_case(args.app.resolve(strict=True), args.archive_sha256, guide(), args.output,
             "guide.json", False, scenario=exercise)

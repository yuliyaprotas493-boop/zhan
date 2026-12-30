"""Resume an older item in front of an abandoned POST. Use the real 30-second lease."""
from time import monotonic

from playwright.sync_api import expect


def leaseorder(ui):
    resumed = "恢复后核对桌子数量"
    interrupted = "中途关窗的值班安排"
    if ui.fresh:
        ui.start_chat()
        endpoint = ui.origin + "/api/stage-e/dialogue"
        app = ui.p.url
        attempts, checks, held = [], [], []

        def observe(request):
            if request.url == endpoint and request.method == "POST":
                data = request.post_data_json
                attempts.append((data["text"], data["requestId"], monotonic()))
            elif request.url.startswith(endpoint + "/request/"):
                checks.append(request.url.rsplit("/", 1)[-1])

        def stall(route):
            if route.request.method == "POST":
                # Keep the real POST pending until the sender has unloaded.
                held.append(route)
            else:
                route.fallback()

        other = ui.ctx.new_page()
        ui.ctx.on("request", observe)
        try:
            ui.p.bring_to_front()
            ui.inp.fill(resumed)
            ui.ctx.set_offline(True)
            ui.tap("存为本机笔记")
            expect(ui.btn("暂停投递")).to_be_visible(timeout=22000)
            ui.tap("暂停投递")
            expect(ui.btn("恢复投递")).to_be_visible()
            ui.ctx.set_offline(False)
            assert not attempts and not ui.api("dialogue")["rooms"]
            # Leave the second tab as the sole possible sender. The original
            # browser context and its encrypted queue stay alive throughout.
            ui.p.goto("about:blank")
            other.bring_to_front()
            other.goto(app, wait_until="commit")
            other.get_by_role("button", name="BOT", exact=True).first.click()
            other.get_by_role("button", name="和户部对话", exact=True).first.click()
            other.get_by_role("textbox", name="对话草稿").fill(interrupted)
            other.route(endpoint, stall)
            with other.expect_request(lambda r: r.method == "POST" and r.url == endpoint):
                other.get_by_role("button", name="存为本机笔记", exact=True).first.click()
            # Chromium emits the request before Playwright receives its route.
            deadline = monotonic() + 3
            while not held and monotonic() < deadline:
                other.wait_for_timeout(20)
            assert len(held) == len(attempts) == 1 and attempts[0][0] == interrupted
            # Closing a page with an unresolved interception can let Chromium
            # forward it. Unload first, then drop it before removing the tab.
            other.goto("about:blank", wait_until="commit")
            held[0].abort()
            other.close()
            ui.p.bring_to_front()
            ui.p.goto(app, wait_until="commit")
            ui.btn("和Muse对话").wait_for()
            ui.start_chat()
            ui.tap("历史")
            book = ui.dialog.locator(".org-delivery")
            book.locator("summary").click()
            entries = book.locator(".rc-record")
            older = entries.filter(has_text="Muse")
            orphan = entries.filter(has_text="户部")
            expect(entries).to_have_count(2, timeout=18000)
            expect(older).to_contain_text("已暂停")
            expect(orphan).to_contain_text("正在投递")
            ui.tap("恢复投递", older)
            expect(older).to_contain_text("等待投递")
            expect(orphan).to_contain_text("正在投递")
            assert not ui.api("dialogue")["rooms"] and len(attempts) == 1
            ui.shot("lease-active")
            # No manual refresh, fake clock, direct database writes or retries.
            expect(orphan).to_contain_text("送达待核", timeout=48000)
            expect(older).to_contain_text("已送达本机", timeout=22000)
            assert [text for text, _, _ in attempts] == [interrupted, resumed]
            assert attempts[0][1] != attempts[1][1] and checks.count(attempts[0][1]) >= 2
            elapsed = attempts[1][2] - attempts[0][2]
            assert elapsed >= 29 and ui.row["posts"].count("dialogue") == 1
            ui.row.update(waitedSeconds=round(elapsed, 2), interruptedRetries=0,
                          orphanChecks=checks.count(attempts[0][1]), resumedSent=1)
            ui.shot("lease-expired")
        finally:
            ui.ctx.set_offline(False)
            ui.ctx.remove_listener("request", observe)
            if not other.is_closed():
                other.close()
    rooms = ui.api("dialogue")["rooms"]
    assert len(rooms) == 1 and rooms[0]["revision"] == 1
    turns = ui.api("dialogue/" + rooms[0]["id"])["turns"]
    assert [turn["text"] for turn in turns] == [resumed]
    ui.row["registered"] = len(turns)

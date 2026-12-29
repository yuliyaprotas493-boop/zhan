"""Offline Chromium test. Pass a directory to retain desktop and mobile screenshots."""
import os
import secrets
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
GOAL = "整理本周工作清单"


def exercise(browser, tmp, output, name, width, height, controlled=False):
    from stage_e import server

    from stage_e.test_batch1_independent import one_write
    goal = "仅将本句原样登记到 goal.txt" if controlled else GOAL
    wb = server.Workbench(tmp / name, one_write if controlled else None)
    key = secrets.token_urlsafe()
    hub = server.Hub()
    wb.listeners.append(hub.publish)
    handler = server.make_handler(wb, key, hub)
    with server.QuietServer(("127.0.0.1", 0), handler) as http:
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        page = browser.new_page(viewport=dict(width=width, height=height),
                                is_mobile=width < 500, has_touch=width < 500)
        page.set_default_timeout(12000)
        errors, requests, views = [], [], []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        def lose_first_response(route):
            requests.append(route.request.post_data_json)
            if len(requests) == 4:
                route.abort("connectionreset")
                return
            response = route.fetch(timeout=60000)
            assert response.status == 200, response.status
            views.append(response.json())
            if len(views) == 1:
                route.abort("connectionreset")
            else:
                route.fulfill(response=response)

        page.route("**/api/stage-e/goals", lose_first_response)
        def connect():
            page.get_by_label("菜单与对话").click()
            page.get_by_placeholder("输入连接密钥").fill(key)
            page.get_by_role("button", name="连接", exact=True).click()
            page.get_by_role("button", name="断开连接").wait_for()
            page.locator(".scrim").click(position={"x": 3, "y": 5})

        def stored():
            return page.evaluate("""Object.entries(sessionStorage)
                .filter(([key]) => key.startsWith('stage-e.pending-goal.'))""")

        try:
            page.goto(f"http://127.0.0.1:{http.server_port}/stage-e-genui.html")
            connect()
            for attempt in range(3):
                page.get_by_label("记一件事").click()
                field = page.locator(".input-sheet input")
                expect(field).to_have_value(goal if attempt == 1 and name != "desktop" else "")
                if attempt != 1 or name == "desktop":
                    field.fill(goal)
                page.get_by_role("button", name="记下").click()
                if attempt == 0:
                    page.get_by_text("提交结果尚未确认，可用原文重试。").wait_for(timeout=60000)
                    assert len(stored()) == 1 and goal not in str(stored())
                    if name == "desktop":
                        page.reload()
                        connect()
                    continue
                expect(page.locator('[data-card-id^="live-ws-"]')).to_have_count(attempt, timeout=60000)
                assert not stored()
                if attempt == 1:
                    assert requests[0] == requests[1] and requests[0]["requestId"]
                    assert views[0]["id"] == views[1]["id"]
                    view = views[1]
                    if controlled:
                        assert view["task_passed"] and view["executionFacts"]["receiptCount"] == 1
                        assert view["deliverable"]["text"] == goal
                        url = f"http://127.0.0.1:{http.server_port}/api/stage-e/workspaces/{view['id']}/handoff"
                        out = page.request.post(url, data={}, headers={"Authorization": "Bearer " + key})
                        assert out.ok and out.json()["handoff"]["rerunCompletedUnits"] == []
                        assert out.json()["executionFacts"]["handoffs"] == 1
                        assert wb.meta(view["id"])["attempts"] == {"intake": 1}
                        view = out.json()
                    else:
                        assert wb.meta(view["id"])["planner"] == "local-generative-planner"
                    facts = view["executionFacts"]
                    print(name, view["status"], facts, flush=True)
                    page.screenshot(path=output / f"{name}-tasks.png", animations="disabled")
                    for card in ("ws", "del"):
                        if card == "del":
                            page.get_by_label("打开快捷轮盘").click()
                            page.get_by_role("button", name="成果", exact=True).click()
                        tile = page.locator(f'[data-card-id="live-{card}-{view["id"]}"]')
                        expect(tile).to_have_text(goal)
                        tile.dblclick()
                        detail = page.get_by_role("dialog", name="详情")
                        for label, field_name in [("负责人", "owner"), ("首个动作", "firstAction"),
                                                  ("回执", "receiptCount"), ("交接", "handoffs"),
                                                  ("待处理", "pending"), ("审查", "review"), ("验收", "acceptance")]:
                            if facts[field_name] is not None:
                                expect(detail).to_contain_text(f"{label} {facts[field_name]}")
                        assert detail.evaluate("el => el.scrollWidth <= el.clientWidth")
                        detail.locator(".sheet-bar").click(position={"x": 4, "y": 5})
                        page.screenshot(path=output / f"{name}-{card}.png", animations="disabled")
                        detail.locator(".card-title").first.dblclick()
                        expect(detail).to_have_count(0)
            assert requests[2]["requestId"] != requests[1]["requestId"]
            assert views[2]["id"] != views[1]["id"] and len(wb.list_goals()) == 2
            # Simulate a connection drop before delivery and explicitly disconnect.
            page.get_by_label("记一件事").click()
            page.locator(".input-sheet input").fill(goal)
            page.get_by_role("button", name="记下").click()
            page.get_by_text("提交结果尚未确认，可用原文重试。").wait_for()
            assert len(stored()) == 1
            page.get_by_label("菜单与对话").click()
            page.get_by_role("button", name="断开连接").click()
            assert not stored()
            assert not errors, errors
        finally:
            page.close()
            http.shutdown()
            thread.join()


def main():
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        output = Path(sys.argv[1]) if len(sys.argv) > 1 else tmp
        output.mkdir(parents=True, exist_ok=True)
        os.environ.update(CONSOLE_DATA_DIR=directory, GENAI_SPANS_DB=str(tmp / "ledger.sqlite3"),
                          STAGE_E_MODEL_ROUTE_FILE="", STAGE_E_MODEL_ALLOW_PAID="0")
        from stage_e import server
        from stage_e.model_config import resolve_route
        assert resolve_route()[0] is None
        server.STATIC = tmp / "dist"
        subprocess.run([ROOT / "node_modules/.bin/vite", "build", "--config", "vite.stage-e-genui.config.ts",
                        "--outDir", server.STATIC], cwd=ROOT, check=True)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            for profile in [("desktop", 1366, 900), ("mobile", 390, 844)]:
                exercise(browser, tmp, output, *profile)
            exercise(browser, tmp, output, "controlled", 390, 844, controlled=True)
            browser.close()


if __name__ == "__main__":
    main()

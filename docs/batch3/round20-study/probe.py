"""One fresh offline owner rehearsal. Emit only selected fields, with no links or credentials."""
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import pty
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect

ZIP = "f5cfc02f48f48a432c0031fb762983386333adfa576d3c453656b35ffd3782c3"
ASK = "请帮我比较这几种方案的总成本"
SAMPLES = {"预算": dict(最短月数=2, 最长月数=9, 总预算元="3200.00")}
for i, quote in enumerate((("按月借用", "0", "360", "90"), ("买断", "1300", "120", "30"),
                           ("联合维护", "850", "220", "0"), ("外包", "500", "300", "80"),
                           ("专用设备", "3100", "20", "0")), 1):
    name, upfront, monthly, end = quote
    SAMPLES[name] = dict(方案=name, 依据=f"本地演练报价{i}", 一次性元=upfront, 每月元=monthly, 退出元=end)


@contextmanager
def service(base):
    master, slave = pty.openpty()
    args = [sys.executable, "start.py", "--compare-costs", "--data", str(base / "trial"),
            "--sample-dir", str(base / "quotes"), "--port", "0"]
    env = dict(HOME=str(base), TMPDIR=str(base), PATH="/usr/bin:/bin", LANG="C.UTF-8")
    server = subprocess.Popen(args, cwd=base / "zhan-local", env=env, stdout=slave, stderr=subprocess.PIPE)
    os.close(slave)
    with os.fdopen(master, "r", encoding="utf-8") as tty:
        try:
            for line in tty:
                if "#launch=" in line:
                    assert urlsplit(line.strip()).hostname == "127.0.0.1"
                    yield line.strip()
                    return
            raise RuntimeError("No one-time handshake")
        finally:
            if server.poll() is None:
                server.send_signal(signal.SIGINT)
            server.communicate(timeout=15)
            assert server.returncode == 0


def pick(obj, keys):
    return {key: obj[key] for key in keys.split() if key in obj}


def inspect(view):
    state, facts = view["projectDelivery"], view["executionFacts"]
    counts = Counter((u["capability"], u["state"], u["receiptStatus"]) for u in view["kernel"]["units"])
    return dict(**pick(view, "status statusLabel verdictLabel task_passed integrity_passed costLabel"),
                deliverable=bool((view.get("deliverable") or {}).get("present")),
                executionFacts=pick(facts, "receiptCount handoffs pending review acceptance"),
                projectDelivery=pick(state, "verified accepted rehearsal trialNoSigner automatic attention"),
                participants=[pick(p, "name receipts") for p in state["participants"]],
                units=[dict(capability=cap, state=state, receiptStatus=status, count=n)
                       for (cap, state, status), n in counts.items()])


def observe(context, link, work):
    origin = "http://" + urlsplit(link).netloc
    sent, errors = [], []

    def gate(route):
        request = route.request
        u = urlsplit(request.url)
        if u.scheme != "http" or u.netloc != urlsplit(link).netloc or "launch=" in u.query:
            errors.append("unexpected request")
            return route.abort()
        if request.method == "POST":
            sent.append(u.path.rsplit("/", 1)[-1])
        route.continue_()

    def get(path):
        status, body = page.evaluate("""async path => {
            const r = await fetch('/api/stage-e/' + path, {cache: 'no-store', credentials: 'same-origin'});
            return [r.status, await r.json()];
        }""", path)
        assert status == 200, (path.split("/")[0], status)
        return body

    context.route("**/*", gate)
    page = context.new_page()
    try:
        page.goto(link, wait_until="commit")
        expect(page.get_by_text("任务", exact=True)).to_be_visible()
        assert page.url == origin + "/stage-e-genui.html"
    except Exception:
        raise RuntimeError("Browser handshake failed") from None
    before = get("workspaces")
    assert before["trialNoSigner"] and not before["workspaces"]
    page.get_by_role("button", name="说说我的想法").click()
    page.locator("#wish").fill(ASK)
    with page.expect_response(lambda r: r.url.endswith("/api/stage-e/goals")) as admission:
        page.get_by_role("button", name="交给绽", exact=True).click()
    first = admission.value.json()
    assert admission.value.status == 200 and first["text"] == ASK and first["status"] == "running"
    page.close()
    assert not context.pages
    gid = first["id"]
    meta = json.loads((work / "goals" / gid / "meta.json").read_bytes())
    closed = dict(status=meta["status"], receipts=len(meta["receipts"]))
    deadline = monotonic() + 20
    path = "workspaces/" + gid
    while monotonic() < deadline:
        meta = json.loads((work / "goals" / gid / "meta.json").read_bytes())
        if meta["status"] == "awaiting_review":
            break
        sleep(.15)
    assert not context.pages and meta["status"] == "awaiting_review"
    page = context.new_page()
    page.goto(origin + "/stage-e-genui.html")
    current = get(path)
    assert current["status"] == "awaiting_review"
    latest = get("workspaces")
    directory = get("directory")
    assert len(latest["workspaces"]) == 1 and latest["workspaces"][0]["id"] == gid
    assert not latest["remainingObjectives"] and latest["trialNoSigner"]
    assert len(directory["seats"]) == 7 and len(directory["operators"]) == 5 and len(directory["bots"]) == 14
    seats = []
    for seat in directory["seats"]:
        profile = get("members/" + (seat["holder"] or seat["founder"]))
        seats.append(dict(name=seat["name"], occupied=bool(seat["holder"]), status=seat["status"], current=len(profile["current"]),
                          history=len(profile["history"])))
    operators = []
    active = {p["id"]: p["receipts"] for p in current["projectDelivery"]["participants"]}
    for o in directory["operators"]:
        profile = get("members/" + o["id"])
        assert o["receipts"] == active.get(o["id"], 0)
        tasks = profile["current"]
        assert all(t["goalId"] == gid for t in tasks)
        operators.append(dict(name=profile["name"], receipts=o["receipts"], steps=profile["steps"],
                              current=[pick(t, "title role reason state receipts errors steps") for t in tasks]))
    assert sum(active.values()) == len(SAMPLES) == sum(p["steps"] or 0 for p in operators)
    verify = get(path + "/verify")
    discussions = get("deliberations")
    assert verify["verdict"] == "PENDING" and not discussions["items"] and not discussions["actionAllowed"]
    assert closed["status"] == "running" and closed["receipts"] < len(SAMPLES)
    assert len(meta["receipts"]) == len(SAMPLES) and "index" not in meta["receipts"]
    assert not meta["modelCalls"] and not list(work.glob("goals/*/acceptance.json"))
    review = work / "private/review-requests"
    assert len(list(review.glob("*.json"))) == len(SAMPLES) and not list(review.glob("*.sig"))
    card = page.locator('[data-card-id^="live-ws-"]')
    expect(card).to_have_count(1)
    banner = page.get_by_text("核对已完成。演练未连接独审员，已留在待审。", exact=True)
    expect(banner).to_be_visible()
    banner_text = banner.inner_text()
    card.dblclick()
    sheet = page.get_by_role("dialog", name="详情")
    expect(sheet).to_contain_text("本次演练没有独立签署人")
    assert not sheet.locator("a[download]").count() and not sheet.get_by_text("演练签收", exact=True).count()
    first_actor = next(p for p in operators if p["receipts"])
    sheet.get_by_role("button", name=first_actor["name"] + " · " + str(first_actor["receipts"]) + " 份").click()
    expect(page.get_by_text(first_actor["current"][0]["title"], exact=True)).to_be_visible()
    expect(page.get_by_text(first_actor["current"][0]["reason"], exact=False)).to_be_visible()
    assert not errors and sent == ["launch", "intent-preview", "goals"]
    assert len(latest["workspaces"]) == len(list(work.glob("goals/*/meta.json"))) == 1
    page.close()
    return dict(zipSha256=ZIP, question=ASK, before=pick(before,"costScope inventorySize trialNoSigner"),
                submitted=inspect(first), onClose=closed, afterReopen=inspect(current), banner=banner_text,
                objectivesLeft=latest["remainingObjectives"], seats=seats, bots=len(directory["bots"]),
                operators=operators, verification=pick(verify,"verdict reason"),
                discussionCount=len(discussions["items"]), postRoutes=sent)


def run(package):
    assert sha256(package.read_bytes()).hexdigest() == ZIP
    with TemporaryDirectory() as temp:
        base = Path(temp).resolve()
        subprocess.run(["unzip", "-q", str(package), "-d", str(base)], check=True)
        (base / "quotes").mkdir()
        for name, obj in SAMPLES.items():
            (base / "quotes" / (name + ".json")).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        with service(base) as link, sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path="/usr/bin/chromium")
            context = browser.new_context(viewport=dict(width=390, height=844), has_touch=True, is_mobile=True)
            result = observe(context, link, base / "trial/work")
            result["revision"] = json.loads((base / "zhan-local/manifest.json").read_bytes())["revision"]
            result["chromium"] = browser.version
            print(json.dumps(result, ensure_ascii=False, indent=2))
            browser.close()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    os.umask(0o077)
    for name in ("DEBUG", "PWDEBUG"):
        os.environ.pop(name, None)
    run(Path(sys.argv[1]).resolve())

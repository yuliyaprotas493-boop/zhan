"""Private five-stage check in an installed kit. No collector, production paths or network."""
from datetime import datetime, timezone
import json
import os
import subprocess
import sys
import time

from playwright.sync_api import expect


_MARK = "NEVER-SHARE-FIVE-DOCUMENTS"


def fixture(ui):
    root = ui.home / ("five-" + ui.row["phase"])
    root.mkdir(mode=0o700)
    work, data, public, results = (root / key for key in ("work", "data", "public", "results"))
    trial = work / "orca-trial"
    for item in (work, trial, data, public, results):
        item.mkdir(mode=0o700)
    now = time.time()
    def iso(age):
        return datetime.fromtimestamp(now - age, timezone.utc).isoformat()
    n = 3 if ui.fresh else 1
    docs = [
        ("会话原件", trial/"sessions-live.json", dict(generatedAt=iso(13), counts=dict(running=n, active=1, unverified=0))),
        ("动态", work/"u05-space-feed.json", dict(updatedAt=iso(9), dataStatus=dict(running=1))),
        ("会话副本", data/"sessions-live.json", dict(generatedAt=iso(78 if ui.fresh else 13))),
        ("总览快照", data/"console-snapshot.json", dict(generatedAt=iso(5), working=dict(sessionsRunning=1))),
        ("已发布快照", public/"console-snapshot.json", dict(generatedAt=iso(183 if ui.fresh else 4))),
    ]
    for _, path, sample in docs:
        path.write_text(json.dumps(dict(sample, name=_MARK, pid=732591, cmd=_MARK,
                                        unrelated={"detail": _MARK, "path": str(root)})))
    originals = {path: path.read_bytes() for _, path, _ in docs}
    out = results/"freshness-live.json"
    command = [sys.executable, "-IB", ui.app.parent/"tools/zhan_freshness_probe.py",
               "--space-work", work, "--data", data, "--public", public, "--output", out]
    result = subprocess.run(command, capture_output=True, timeout=10,
                            env=dict(PATH=os.defpath, HOME=str(ui.home)))
    assert result.returncode == 0 and not result.stderr and out.stat().st_mode & 0o777 == 0o600
    assert str(root) not in result.stdout.decode() and _MARK not in result.stdout.decode()
    return docs, originals, out


def freshprobe(ui):
    p = ui.p
    docs, originals, cli = fixture(ui)
    assert ui.api("dialogue/snapshots")["mode"] == "none"
    ui.tap("菜单与对话")
    p.get_by_label("搜索工作台").fill("数据新鲜度")
    p.locator(".drawer-results").get_by_text("数据新鲜度", exact=True).click()
    health = p.get_by_role("region", name="数据新鲜度", exact=True)
    summary = health.get_by_text("核对五份快照", exact=True)
    summary.click()
    begin = ui.btn("开始本次核对", health)
    expect(begin).to_be_disabled()
    def choose(title, path):
        with p.expect_file_chooser() as picked:
            ui.tap(("重选" if ui.btn("重选"+title,health).count() else "选择")+title,health)
        picked.value.set_files(path)
    choose(docs[0][0], docs[1][1])
    expect(health.get_by_role("alert")).to_contain_text("按所示名称")
    for title, path, _ in docs:
        choose(title, path)
    expect(begin).to_be_enabled()
    begin.evaluate("el=>el.scrollIntoView({block:'center'})")
    ui.shot("selected")
    with p.expect_response(lambda r: r.url.endswith("/dialogue/sources") and r.request.method=="POST" and
                           r.request.post_data_json.get("op")=="probe") as observed:
        ui.tap("开始本次核对", health)
    reply = observed.value
    roles = ("sessions", "feed", "mirror", "snapshot", "published")
    assert reply.request.post_data_json == dict(op="probe", samples={k:d[2] for k,d in zip(roles, docs)})
    assert reply.ok
    body = reply.json()
    assert body["actionAllowed"] is False and body["liveDispatch"] is False
    report = body["report"]
    result = health.get_by_role("region", name="本次快照核对")
    expect(result).to_contain_text("采集进程数量与身份未核对")
    expect(result.locator("li")).to_have_count(5)
    if ui.fresh:
        expect(result).to_contain_text("同轮人数不一致")
        expect(result).to_contain_text("在跑人数 会话 3 · 动态 1 · 总览 1")
    else:
        expect(result).to_contain_text("在跑人数 会话 1 · 动态 1 · 总览 1")
    result.evaluate("el=>el.scrollIntoView({block:'center'})")
    ui.shot("checked")
    with p.expect_download() as download:
        ui.tap("下载检查报告", result)
    assert download.value.suggested_filename=="freshness-live.json"
    copy = cli.parents[1]/"freshness-live.json"
    download.value.save_as(copy)
    assert json.loads(copy.read_text()) == report
    def statuses(r):
        assert set(r)=={"schema","scope","at","level","maxAgeSec","checks","running"}
        assert r["level"] == ("alarm" if ui.fresh else "warn")
        assert all(not (set(c)-{"name","level","ageSec"}) for c in r["checks"])
        assert r["running"] == dict(sessions=3 if ui.fresh else 1, feed=1, snapshot=1)
        levels = {c["name"]:c["level"] for c in r["checks"]}
        assert levels["writerUnverified"] == "warn" and "singleWriter" not in levels
        assert levels["published"] == levels["runningConsistency"] == ("alarm" if ui.fresh else "ok")
        return levels
    assert statuses(report) == statuses(json.loads(cli.read_text()))
    for value in (str(body), cli.read_text(), health.inner_text()):
        assert all(m not in value for m in (_MARK, "732591", str(ui.home), "采集进程 0"))
    assert not ui.api("dialogue/sources")["connected"]
    choose(docs[-1][0], docs[0][1])
    expect(result).to_have_count(0)
    expect(begin).to_be_disabled()
    summary.click()
    expect(begin).to_have_count(0)
    summary.click()
    expect(begin).to_be_disabled()
    summary.click()
    area = p.get_by_role("region", name="接入旧版快照")
    ui.tap("接入旧版快照", area)
    with p.expect_file_chooser() as picked:
        ui.tap("选择快照文件", area)
    picked.value.set_files([copy if ui.fresh else cli])
    expect(area).to_contain_text("已核对 1 份原件", timeout=45000)
    expect(health).to_contain_text("这批快照由你选入", timeout=45000)
    expect(health).to_contain_text("在跑人数 会话 3 · 动态 1 · 总览 1" if ui.fresh else "在跑人数 会话 1 · 动态 1 · 总览 1")
    health.locator("summary").filter(has_text="数据时效与一致性检查明细").click()
    stages = health.get_by_role("list", name="会话到发布的五段时效")
    expect(stages.locator("li")).to_have_count(5)
    expect(health).to_contain_text("采集进程数量与身份未核对")
    assert "采集进程 0" not in health.inner_text()
    stages.evaluate("el=>el.scrollIntoView({block:'center'})")
    ui.shot("imported")
    assert all(path.read_bytes()==raw for path,raw in originals.items())
    ui.row.update(stageCount=5, sameRules=True, writerVerified=False, stageLevels=statuses(report),
                  reimported="download" if ui.fresh else "tool", privateContentSent=False)

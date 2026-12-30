"""Packaged receivers and the actual workbench UI, using only private synthetic requests."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from time import monotonic

from playwright.sync_api import expect


CLIENTS = {"claude-code": "Claude", "codex": "Codex", "qoder": "Qoder", "qoder-cn": "Qoder CN",
           "zcode": "ZCode", "gemini": "Gemini", "opencode": "OpenCode"}


def fragments(guide, kit, box):
    """Read the UI's proposed arguments. No shell execution or config writes."""
    choose = guide.get_by_label("审批客户端")
    form = guide.locator(".ag-template")
    choose.select_option("claude-code")
    form.locator("summary").click()
    form.get_by_label("安装包目录").fill(str(kit))
    form.get_by_label("收件箱目录").fill(str(box))
    output = {}
    for agent in CLIENTS:
        choose.select_option(agent)
        sample = form.locator("pre code").inner_text()
        env = ["CONSOLE_V9_DENY_ONLY=1", "CONSOLE_HOOK_INBOX=" + str(box)]
        if agent == "opencode":
            assert [shlex.split(line) for line in sample.splitlines()] == [["export", e] for e in env]
            expect(form).to_contain_text("tools/console-approval-plugin.mjs")
            output[agent] = env, []
        else:
            entry = json.loads(sample)
            assert len(entry["hooks"]) == 1
            command = shlex.split(entry["hooks"][0]["command"])
            env.append("CONSOLE_HOOK_HOLD_SEC=300")
            args = ["-IB", str(kit / "tools/hook_receiver.py"), agent]
            assert command == ["env", *env, "python3", *args]
            if agent == "gemini":
                assert entry["matcher"] == "run_shell_command|write_file|replace"
                expect(form).to_contain_text("hooks.BeforeTool")
            else:
                expect(form).to_contain_text("hooks.events.PermissionRequest" if agent == "zcode"
                                             else "hooks.PermissionRequest")
            output[agent] = env, args
    form.locator("summary").click()
    expect(form.locator("pre")).to_have_count(0)
    choose.select_option("minimax")
    expect(guide).to_contain_text("MiniMax 没有审批插件")
    expect(form).to_have_count(0)
    choose.select_option("opencode-acp")
    expect(guide).to_contain_text("本页不能发起 ACP 会话")
    expect(form).to_have_count(0)
    return output


def receiver(ui, agent, checked, marker):
    settings, args = checked
    env = dict(HOME=str(ui.home), TMPDIR=str(ui.home), PATH=os.defpath)
    env.update(item.split("=", 1) for item in settings)
    if agent == "opencode":
        # Exercise the shipped module with the project's existing offline adapter.
        from test_zhan_approval_plugins import _PLUGIN
        source = _PLUGIN.replace("./backend/collector/console-approval-plugin.js",
                                 "./tools/console-approval-plugin.mjs")
        assert "./tools/console-approval-plugin.mjs" in source
        return subprocess.Popen([shutil.which("node"), "--input-type=module", "-e", source],
                                cwd=ui.app.parent, env=env, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    gemini = agent == "gemini"
    payload = dict(hook_event_name="BeforeTool" if gemini else "PermissionRequest",
                   session_id="fixture", tool_name="run_shell_command" if gemini else "Bash",
                   tool_input={"command": marker})
    process = subprocess.Popen([sys.executable, *args], cwd=ui.home, env=env, text=True,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    process.stdin.write(json.dumps(payload))
    process.stdin.close()
    process.stdin = None
    return process


def hookguide(ui):
    p = ui.p
    box = ui.home / "data/zhan/personal/desk/private/approval-inbox"
    assert box.is_relative_to(ui.home)
    endpoint = ui.origin + "/api/stage-e/dialogue/approvals"
    reads = []

    def track(r):
        if r.url == endpoint and r.method == "GET":
            reads.append(monotonic())

    p.on("request", track)
    ui.tap("菜单与对话")
    p.get_by_label("搜索工作台").fill("全部想法与裁决")
    p.locator(".drawer-results").get_by_text("全部想法与裁决", exact=True).click()
    area = p.get_by_role("region", name="本机插件收件箱")
    guide = area.locator(".approval-guide")
    expect(guide).to_have_js_property("open", False)
    if ui.fresh:
        assert not box.exists() and not reads
        ui.shot("opt-in")
        assert not reads
        guide.get_by_text("接入本机审批", exact=True).click()
        expect(guide).to_contain_text("本机收件未开启")
        guide.get_by_text("开启个人空间收件", exact=True).click()
        expect(guide).to_contain_text("./start.py start --local-approvals --browser")
        ui.shot("startup")
        snippets = fragments(guide, Path("/安装包 示例"), Path("/个人空间/approval-inbox"))
        assert len(snippets) == 7 and len(reads) == 1 and not box.exists()
        assert "dialogue/approvals" not in ui.row["posts"]
        expect(ui.btn("拒绝本次申请", area)).to_have_count(0)
        ui.row.update(enabled=False, initialReads=0, expandedReads=len(reads), templates=len(snippets))
        return

    assert box.is_dir() and not list((box / "pending").glob("*.json"))
    expect(area).to_contain_text("暂时没有收到插件申请")
    guide.get_by_text("接入本机审批", exact=True).click()
    expect(guide).to_contain_text("本机收件已开启")
    snippets = fragments(guide, ui.app.parent, box)
    marker = "synthetic-private-inbox-DONTDISPLAY"
    assert str(box) not in area.inner_text()
    completed = []
    for agent, name in CLIENTS.items():
        guide.get_by_label("审批客户端").select_option(agent)
        summary = guide.locator(".ag-current")
        expect(summary).to_contain_text("暂无记录")
        process = receiver(ui, agent, snippets[agent], marker)
        try:
            deadline = monotonic() + 15
            while not list((box / "pending").glob("*.json")):
                assert process.poll() is None and monotonic() < deadline
                p.wait_for_timeout(50)
            ui.tap("刷新权限申请", area)
            expect(summary).to_contain_text(name + " · 待核对 1 条", timeout=12000)
            ui.tap("定位这次申请", guide)
            expect(ui.btn("拒绝本次申请", area)).to_be_visible()
            assert marker not in p.locator("body").inner_text()
            if not completed:
                ui.shot("request")
            ui.tap("拒绝本次申请", area)
            out, _ = process.communicate(timeout=22)
            assert process.returncode == 0
            if agent == "opencode":
                assert out.splitlines() == ["ready", "archived"]
            else:
                reply = json.loads(out)
                assert (reply["decision"] if agent == "gemini" else
                        reply["hookSpecificOutput"]["decision"]["behavior"]) == "deny"
            ui.tap("刷新权限申请", area)
            expect(summary).to_contain_text("插件已归档拒绝", timeout=15000)
            ui.tap("查看这条记录", guide)
            item = area.locator("summary").filter(has_text=name + " · 权限申请")
            expect(item).to_contain_text("插件已归档拒绝")
            expect(item.locator("..")).to_have_js_property("open", True)
            completed.append(agent)
        finally:
            if process.poll() is None:
                process.terminate()
                process.communicate(timeout=10)
    result = ui.api("dialogue/approvals")
    assert result["enabled"] and not result["actionAllowed"] and not result["liveDispatch"]
    assert not result["truncated"] and not result["incomplete"] and marker not in str(result)
    assert len(result["rows"]) == 7 and {r["agent"] for r in result["rows"]} == set(CLIENTS)
    assert all(r["state"] == "archived" for r in result["rows"])
    assert ui.row["posts"].count("dialogue/approvals") == 7 and not list((box / "pending").glob("*.json"))
    expect(guide).to_contain_text("本页有 7 家插件的记录")
    expect(ui.btn("拒绝本次申请", area)).to_have_count(0)
    ui.row.update(enabled=True, archived=completed, synthetic=True, vendorClientsConnected=False)
    guide.locator(".ag-current").scroll_into_view_if_needed()
    ui.shot("receipts")

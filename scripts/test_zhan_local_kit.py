"""Builder-side, opt-in offline smoke test on a real extracted trial. No owner key output."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
import pty
import re
from pathlib import Path
import select
import shutil
import signal
from time import monotonic, sleep
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright
from zhan_local_kit import BINARIES, TS_COMPILER, TS_HASHES, build, git


@contextmanager
def serve(folder, interpreter, *, launch=False, options=(), default_home=False):
    home = folder / "newuser" if default_home else folder
    data = home / ".local/share/zhan-trial" if default_home else folder / "demo"
    env = dict(PATH="/usr/bin:/bin", HOME=str(home), TMPDIR=str(folder), LANG="C.UTF-8")
    # Exercise the standard library path without user site-packages or repository imports.
    command = [interpreter, "-I", "-B", "-S", "zhan-local/start.py"]
    if launch:
        opener = folder / "open-local"
        opener.write_text("#!/usr/bin/python3\nimport pathlib,sys\npathlib.Path('page').write_text(sys.argv[1])\n")
        opener.chmod(0o700)
        env["BROWSER"] = str(opener)
        command = [interpreter, "zhan-local/start.py", "--browser"]
    command.extend(["--port", "0", *([] if default_home else ["--data", str(data)]), *options])
    proc = subprocess.Popen(command, env=env, cwd=folder,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert select.select([proc.stdout], [], [], 12)[0], "server startup timeout"
        line = proc.stdout.readline()
        if not line:
            raise RuntimeError("trial failed to start")
        url = line.split()[0]
        assert urlsplit(url).hostname == "127.0.0.1"
        key = json.loads((data / "work/.owner").read_bytes())
        assert key not in line
        yield url, key
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
        stdout, stderr = proc.communicate(timeout=8)
        if proc.returncode == 0:
            assert key not in stdout + stderr and "#launch=" not in stdout + stderr
            assert launch or "cryptography" in stderr


def connect(browser, url, key, width=390):
    page = browser.new_page(viewport={"width": width, "height": 844}, is_mobile=width < 800,
                            has_touch=width < 800, timezone_id="Asia/Shanghai")
    page.set_default_timeout(9000)
    blocked = []

    def local(route):
        if (urlsplit(route.request.url).netloc == urlsplit(url).netloc
                and "token=" not in route.request.url and key not in route.request.url):
            return route.continue_()
        blocked.append(True)
        return route.abort()

    page.route("**/*", local)
    page.goto(url)
    page.get_by_label("菜单与对话").click()
    page.get_by_placeholder("输入连接密钥").fill(key)
    page.get_by_role("button", name="连接", exact=True).click()
    expect(page.get_by_text("任务", exact=True)).to_be_visible()
    return page, blocked



def terminal_connection(browser, folder, python):
    # Capture the private terminal in memory. Never include links in test output.
    master, slave = pty.openpty()
    proc = subprocess.Popen([python, "zhan-local/start.py", "--port", "0", "--data", str(folder / "demo")],
                            cwd=folder, env=dict(HOME=str(folder), PATH="/usr/bin:/bin", TMPDIR=str(folder)),
                            stdout=slave, stderr=subprocess.PIPE)
    os.close(slave)
    try:
        output = b""
        while b"#launch=" not in output or not output.endswith(b"\n"):
            assert select.select([master], [], [], 10)[0], "no terminal link"
            output += os.read(master, 4096)
        link, = re.findall(rb"http://127[.]0[.]0[.]1:[0-9]+/stage-e-genui.html#launch=[A-Za-z0-9_-]{43}", output)
        owner = json.loads((folder / "demo/work/.owner").read_bytes()).encode()
        assert owner not in output
        page = browser.new_page()
        with page.expect_response(lambda r: r.url.endswith("/api/stage-e/launch"), timeout=8000) as response:
            page.goto(link.decode())
        assert response.value.ok
        expect(page.get_by_text("查找内容相同的文件", exact=True).first).to_be_visible()
        assert "#" not in page.url
        page.close()
        print("交互终端一次性链接已连接，地址片段已清除。")
    except Exception:
        raise AssertionError("terminal connection failed") from None
    finally:
        os.close(master)
        proc.send_signal(signal.SIGINT)
        _, stderr = proc.communicate(timeout=6)
        assert b"#launch=" not in stderr


def discuss(browser, folder, python):
    work = folder / "newuser/.local/share/zhan-trial/work"
    assert not work.exists()
    with serve(folder, python, default_home=True) as (url, key):
        page, blocked = connect(browser, url, key, width=1280)
        expect(page.locator(".wish-welcome")).to_be_visible()
        posts = []
        page.on("request", lambda r: posts.append(urlsplit(r.url).path) if r.method == "POST" else None)
        page.get_by_label("记一件事").click()
        wish = "我想讨论如何安排周末的读书时间"
        page.locator(".input-sheet textarea").fill(wish)
        with page.expect_response(lambda r: r.url.endswith("/deliberations") and r.request.method == "POST") as sent:
            page.get_by_role("button", name="仅讨论", exact=True).click()
        assert sent.value.ok and sent.value.json()["actionAllowed"] is False
        expect(page.locator(".discussion").get_by_text(wish, exact=True).first).to_be_visible()
        expect(page.get_by_text("仅在本项目讨论，未开始执行。", exact=True)).to_be_visible()
        assert "/api/stage-e/goals" not in posts and not blocked
        page.close()
    assert not list(work.glob("goals/*/meta.json"))
    assert not list(work.glob("private/units/*/runtime/receipts/*.json"))
    print("默认目录空态可见，仅讨论未派工。")


def exercise(browser, folder, python):
    work = folder / "demo/work"
    titles = ["生成项目文件校验清单", "查找内容相同的文件"]
    with serve(folder, python) as (url, key):
        page, blocked = connect(browser, url, key)
        for i, title in enumerate(titles, 1):
            page.get_by_label("记一件事").click()
            page.locator(".input-sheet :is(input,textarea)").fill(title)
            with page.expect_response(lambda r: r.url.endswith("/goals") and r.request.method == "POST") as sent:
                page.get_by_role("button", name="开始办理", exact=True).click()
            assert sent.value.ok and sent.value.json()["status"] == "awaiting_review", sent.value.status
            pending = ("尚未生成校验清单" if i == 1 else "尚未汇总重复项")
            expect(page.get_by_text("3 份材料已校验，" + pending + "。演练未连接独审员，停在待审。", exact=True)).to_be_visible()
            expect(page.get_by_text("查看交付", exact=True)).to_have_count(0)
            assert len(list(work.glob("goals/*/meta.json"))) == i
            print(title, "等待独审")
        assert not blocked
        page.close()
    receipts = {p: sha256(p.read_bytes()).hexdigest() for p in work.glob("private/units/*/runtime/receipts/*.json")}
    assert len(receipts) == 6 and all(json.loads(p.read_bytes())["status"] == "succeeded" for p in receipts)
    goals = [json.loads(p.read_bytes()) for p in work.glob("goals/*/meta.json")]
    assert {g["text"] for g in goals} == set(titles)
    assert all(not g["modelCalls"] and g["status"] == "awaiting_review" for g in goals)
    assert not list(work.glob("goals/*/acceptance.json"))
    data = folder / "demo"
    cmd = [python, "-B", "-m", "verification.review_packet", "--json", "--workspace", work,
           "--project", data / "samples", "--organization", data / "organization"]
    result = subprocess.run(cmd, cwd=folder, env=dict(PYTHONPATH=str(folder / "zhan-local/backend"), PATH="/usr/bin:/bin"),
                            capture_output=True, check=True)
    review = json.loads(result.stdout)
    assert review["recomputed"] and review["rehearsal"] and len(review["goals"]) == 2
    assert sum(len(g["matchingFileNumbers"]) for g in review["goals"]) == 1
    print("只读独审复算通过，1 组重复，没有签署。")
    with serve(folder, python, launch=True) as (url, again):
        assert key == again
        end = monotonic() + 5
        while not (folder / "page").exists() and monotonic() < end:
            sleep(0.05)
        opener = (folder / "page").read_text()
        assert opener.startswith("file:") and opener.endswith("/open.html") and key not in opener
        # Managed Chromium can forbid file: navigation. Test local connection separately.
        page, blocked = connect(browser, url, again)
        for title in titles:
            expect(page.get_by_text(title, exact=True).first).to_be_visible()
        assert page.url == url and not blocked
        page.close()
    terminal_connection(browser, folder, python)
    assert receipts == {p: sha256(p.read_bytes()).hexdigest() for p in work.glob("private/units/*/runtime/receipts/*.json")}
    print("重开保留两单，6 份 Rust 回执未变化，未签收，无模型调用。")


def check(args):
    with TemporaryDirectory() as d:
        folder = Path(d)
        output = folder / "kit.zip"
        digest = build(args.root, output)
        if not args.preflight_only:
            assert digest == build(args.root, folder / "repeat.zip")
        with ZipFile(output) as archive:
            manifest = json.loads(archive.read("zhan-local/manifest.json"))
            names = set(archive.namelist())
            assert names == {"zhan-local/" + name for name in (*manifest["sha256"], "manifest.json")}
            assert len(names) == len(archive.infolist())
            assert not any(set(Path(name).parts) & {"..", ".git", ".owner", "__pycache__",
                                                    "workspace", "private", "public"} for name in names)
            assert {p for p in names if "node_modules" in Path(p).parts} == {"zhan-local/" + TS_COMPILER}
            for name, expected in TS_HASHES.items():
                assert sha256(archive.read("zhan-local/" + name)).hexdigest() == expected == manifest["sha256"][name]
            assert len([n for n in names if n.endswith("/BOT.md")]) == 14
            assert all(len(archive.read(n).splitlines()) == 3 for n in names if n.endswith("/BOT.md"))
            assert len([n for n in names if "/dist-stage-e-genui/" in n]) == 3
            assert all("zhan-local/backend/" + name in names for name in BINARIES)
            assert not any(n.endswith((".gguf", ".safetensors", ".pem", ".key", ".so")) for n in names)
            assert {n for n in names if archive.getinfo(n).external_attr >> 16 & 0o111} == {
                "zhan-local/" + name for name in manifest["binaries"]
            }
            archive.extractall(folder)
        print(manifest["revision"], digest, output.stat().st_size, "bytes", len(names), "entries")
        check_engine_setup(args.root, args.python, folder, manifest)
        check_preflight(args.python, folder)
        if args.preflight_only:
            return
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=args.chromium, args=["--disable-background-networking"])
            print("Chromium", browser.version)
            discuss(browser, folder, args.python)
            exercise(browser, folder, args.python)
            browser.close()
        check_rejections(args.python, folder)


def check_engine_setup(root, python, folder, manifest):
    # Historical builds must neither require a new helper nor pull in today's copy.
    source = "docs/batch3/round22-engine/"
    base = folder / "zhan-local"
    setup = base / "engine-setup"
    rev = manifest["revision"]
    if (not git(root, "ls-tree", rev, source + "prepare.py") or
            b'KIT_FOLDER = "engine-setup"' not in git(root, "show", rev + ":" + source + "prepare.py")):
        assert not setup.exists()
        return
    names = {"prepare.py", "README.md", "QWEN-LICENSE", "QWEN-CODER-LICENSE"}
    assert {p.name for p in setup.iterdir()} == names
    for name in names:
        data = (setup/name).read_bytes()
        assert data == git(root, "show", rev + ":" + source + name)
        assert sha256(data).hexdigest() == manifest["sha256"]["engine-setup/" + name]

    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": str(folder)}
    out = folder / "engine"
    def prepare(*args):
        proc = subprocess.run([python, "-IBS", "-c", """
import runpy, sys
def offline(event, args):
    if event.startswith("socket.") or event in ("subprocess.Popen", "os.system"):
        raise AssertionError("unexpected network or child process")
sys.addaudithook(offline)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
""", "engine-setup/prepare.py", *args], cwd=base, env=env, capture_output=True, timeout=8)
        assert not out.exists()
        if "--help" in args:
            assert proc.returncode == 0 and all(x in proc.stdout for x in
                    (b"--archive", b"--model", b"--coder", b"--download")), proc.stderr
        else:
            assert proc.returncode == 2 and b"Traceback" not in proc.stderr, proc.stderr

    prepare("--help")
    prepare("--output", out)
    prepare("--output", out, "--archive", folder/"missing")
    prepare("--output", out, "--archive", folder/"missing", "--model", folder/"missing.gguf")
    bad = folder/"bad-archive"
    bad.write_bytes(b"incomplete")
    prepare("--coder", "--output", out, "--archive", bad, "--model", folder/"missing.gguf")

    # Startup must reject helper changes even when the owner did not select development.
    for name in ("prepare.py", "QWEN-CODER-LICENSE"):
        path = setup/name
        original = path.read_bytes()
        try:
            if name == "prepare.py":
                path.write_bytes(original + b"\n# changed\n")
            else:
                path.unlink()
            trial = folder / "damaged-kit"
            result = subprocess.run([python, "-IBS", "start.py", "--data", trial], cwd=base, env=env,
                                    capture_output=True, timeout=8)
            assert result.returncode and "重新解压" in result.stderr.decode() and not trial.exists(), result.stderr
        finally:
            path.write_bytes(original)
    print("引擎准备工具与两份许可已核对。离线查看帮助和缺件拒绝均未联网，包内改动会阻止启动。")


def check_preflight(python, folder):
    node = shutil.which("node")
    assert node, "验证编译器原件和损坏拒绝需要开发机安装 Node.js"
    installed = str(Path(node).resolve().parent)
    compiler = folder / "zhan-local" / TS_COMPILER
    source = compiler.read_bytes()

    def probe(mode, path):
        proc = subprocess.run([python, "-IBS", "-c", r"""
import sys
from pathlib import Path
sys.path[:0] = ['zhan-local/backend', 'zhan-local']
from stage_e import project_server, development, development_queue, development_view
from stage_e import development_intake, proposal_trace, intent_route, guided_author, ts_preflight
if Path("zhan-local/backend/stage_e/development_learning.py").exists():
    from stage_e import development_learning
from start import preflight_notice, verify
mode = sys.argv[1]
if mode == "changed":
    try:
        verify()
    except SystemExit:
        pass
    else:
        raise AssertionError("compiler with changed bytes passed manifest checks")
else:
    verify()
preflight_notice()
case = {"src/panel.tsx": "const label = <span/>;\n}"}
reply = ts_preflight.check(case)
if mode == "installed":
    assert reply["status"] == "invalid" and reply["diagnostics"][0]["code"] == "TS1128"
    assert ts_preflight.check({"card.jsx":"const x=1; const x=2"})["diagnostics"][0]["code"] == "TS2451"
    try:
        guided_author._validate([dict(path="a.ts", old="x", new="}")], {"a.ts":"x"})
    except ValueError as exc:
        assert "TS1128" in str(exc)
    else:
        raise AssertionError("invalid edit passed")
    assert guided_author._validate([dict(path="a.ts", old="1", new="2")], {"a.ts":"const x=1"}) == "clean"
else:
    assert reply["status"] == "unavailable" and not reply["diagnostics"]
    assert guided_author._validate([dict(path="a.ts", old="1", new="2")], {"a.ts":"const x=1"}) == "unavailable"
""", mode], cwd=folder, env={"PATH": path, "HOME": str(folder), "LANG": "C.UTF-8"},
                              capture_output=True, timeout=60)
        assert proc.returncode == 0, proc.stderr.decode()
        assert ("工具可用" if mode == "installed" else "未预检") in proc.stderr.decode()

    probe("installed", installed)
    probe("missing", str(folder/"no-node"))
    try:
        compiler.write_bytes(source[:-1]+b"!")
        probe("changed", installed)
    finally:
        compiler.write_bytes(source)
    print("独立解包的研发模块与语法预检已核对，缺少 Node 或编译器变动均未报告通过。")


def check_rejections(python, folder):
    def reject(*extra):
        proc = subprocess.run([python, "zhan-local/start.py", *extra], cwd=folder, timeout=4,
                              capture_output=True, env={"HOME": str(folder), "PATH": "/usr/bin:/bin"})
        assert proc.returncode and b"Traceback" not in proc.stderr and not proc.stdout

    # Exercise the actual package imports without a checked-out repository, network, engine or inference.
    subprocess.run([python, "-IBS", "-c", r"""
import sys
from pathlib import Path
sys.path[:0] = ['zhan-local/backend', 'zhan-local']
from start import check_sources, materials
from stage_e import development, development_queue, development_view, proposal_trace
from stage_e import change_review, change_set, offline_inference
if b"line_author" in Path("zhan-local/backend/stage_e/local_author.py").read_bytes():
    from stage_e import edit_context, line_author
from members import studio
source = Path("project-copy").absolute()
item = source / "src/stage-e-genui/v9/样例.tsx"
item.parent.mkdir(parents=True)
item.write_bytes(b"export const label = 'hello'\r\n")
(source / "README.md").write_text("试用说明")
values = materials(source)
assert set(values) == {"src/stage-e-genui/v9/样例.tsx", "README.md"}
check_sources(values)
for bad in (b"\x00", b"\xff", b"\r", b"x" * (2 * 1024 * 1024 + 1)):
    try:
        check_sources({"test": bad})
    except SystemExit:
        continue
    raise AssertionError("invalid source accepted")
"""], cwd=folder, env={"PATH": "/usr/bin:/bin"}, check=True, timeout=8)
    target = folder / "engineering"
    develop = ["--develop", str(folder / "no-engine"), "--data", str(target)]
    reject("--proposal-calls", "4")
    reject(*develop)
    reject(*develop, "--proposal-calls", "0")
    reject(*develop, "--compare-costs")
    reject(*develop, "--sample-dir", str(folder / "demo/samples"),
           "--reviewer", str(folder / "zhan-local/reviewer6.json"))
    assert not target.exists()
    print("正式研发模块可离线导入，未授权或冲突的研发启动均遭拒绝。")
    private = folder / "private.json"
    info = json.loads((folder / "zhan-local/reviewer6.json").read_bytes())
    private.write_text(json.dumps(dict(info, private_key="invalid")))
    reject("--reviewer", str(private))
    assert not (folder / ".local/share/zhan-trial").exists()
    (folder / "demo/samples/unapproved.txt").write_text("not authorized")
    reject("--data", str(folder / "demo"))
    (folder / "zhan-local/dist-stage-e-genui/extra.txt").write_text("not public")
    reject()
    print("拒绝多余审查字段、变更样例和多余静态文件。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--preflight-only", action="store_true", help="只测解包、研发导入和语法预检")
    parser.add_argument("--python", default="/usr/bin/python3")
    parser.add_argument("--chromium", default="/usr/bin/chromium")
    check(parser.parse_args())

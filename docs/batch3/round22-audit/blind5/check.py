from playwright.sync_api import sync_playwright,expect
from urllib.parse import urlsplit
from pathlib import Path
from contextlib import contextmanager
import os,sys,signal,subprocess,json,tempfile,select,shutil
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



@contextmanager
def session(kit):
    root=Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(dir=root) as name:
        folder=Path(name)
        os.environ['TMPDIR']=os.environ['HOME']=name
        shutil.copytree(kit,folder/'zhan-local')
        with serve(folder,sys.executable) as (url,key),sync_playwright() as pw:
            b=pw.chromium.launch(executable_path='/usr/bin/chromium',args=['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--no-proxy-server'])
            page,blocked=connect(b,url,key,1280)
            try:
                yield page
            finally:
                b.close()
                assert not blocked

def check(page):
    import re
    def press(pattern):
        page.get_by_role("button",name=re.compile(pattern)).click()
    original='想给外婆过一个安静的生日'
    press('说说我的想法')
    page.get_by_role('textbox').fill(original)
    press('仅讨论')
    dialog=page.get_by_role('dialog')
    field=dialog.get_by_role('textbox')
    for suffix in (' 10:30',' 12:00'):
        press('修改想法|编辑想法')
        expect(field).to_have_value(original)
        try:
            expect(field).to_be_focused(timeout=1800)
        except AssertionError:
            pass
        focused,start,end=field.evaluate('e=>[e===document.activeElement,e.selectionStart,e.selectionEnd]')
        page.keyboard.type(suffix,delay=50)
        page.wait_for_timeout(350)
        actual=field.input_value()
        print(dict(focused=focused,start=start,end=end,expected=original+suffix,actual=actual),flush=True)
        assert focused and start==end==len(original) and actual==original+suffix, '直接续写失败'
        press('取消')
        expect(field).not_to_be_visible()
        expect(dialog.get_by_role('heading',name=original,exact=True)).to_be_visible()
    print('PASS')

if __name__=='__main__':
    with session(Path(sys.argv[1]).resolve()) as page:
        print('Chromium',page.context.browser.version,flush=True)
        check(page)

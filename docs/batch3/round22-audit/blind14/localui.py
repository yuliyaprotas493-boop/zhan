import json,subprocess,signal,tempfile,sys
from pathlib import Path
from contextlib import contextmanager
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect

@contextmanager
def session(kit="zhan-local"):
    with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as d:
        d=str(Path(d)/"data")
        proc=subprocess.Popen([sys.executable,str(Path(kit)/"start.py"),"--port","0","--data",d],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            line=proc.stdout.readline()
            if not line: raise RuntimeError(proc.stderr.read())
            url=line.split()[0]
            key=json.loads((Path(d)/"work/.owner").read_text())
            with connected(url,key) as p: yield p
        finally:
            proc.send_signal(signal.SIGINT)
            proc.communicate(timeout=8)

@contextmanager
def connected(url,key):
    assert urlsplit(url).hostname=="127.0.0.1"
    with sync_playwright() as pw:
        b=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
        p=b.new_page(viewport={"width":1280,"height":844},is_mobile=False,has_touch=False,timezone_id="Asia/Shanghai")
        p.set_default_timeout(4000)
        p.route("**/*",lambda r:r.continue_() if urlsplit(r.request.url).netloc==urlsplit(url).netloc and key not in r.request.url else r.abort())
        p.goto(url)
        p.get_by_label("菜单与对话").click()
        p.get_by_placeholder("输入连接密钥").fill(key)
        p.get_by_role("button",name="连接",exact=True).click()
        expect(p.get_by_text("任务",exact=True)).to_be_visible()
        try: yield p
        finally: b.close()
if __name__=="__main__":
    with session() as p:
        def show():
            p.wait_for_timeout(350)
            print(p.locator("body").aria_snapshot())
        def go(t):
            p.get_by_text(t,exact=True).first.click()
            show()
        show()
        for line in sys.stdin:
            try: exec(line)
            except Exception as e: print(e)

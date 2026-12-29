import os,signal,tempfile,subprocess,pty,sys,atexit
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
root=Path(sys.argv[2])
import hashlib
archive=Path(sys.argv[1])
digest=hashlib.sha256(archive.read_bytes()).hexdigest()
assert digest in ("b844cea2d3cb92e6ec96a9290c3a42397b383454ac80f4494d1cdb4eaf033755","ddd49c29e03e096bf1e61ddac9fb5dfe50931bfbebdd1a0653d64dd4baabbb97")
print("ZIP",digest)
master,slave=pty.openpty()
proc=subprocess.Popen([sys.executable,'-B','start.py','--port','0','--data',root/'trial'],cwd=root/'zhan-local',stdout=slave,stderr=slave,env={'PATH':os.environ['PATH'],'HOME':str(root),'LANG':'C.UTF-8'})
os.close(slave)
@atexit.register
def stop():
    proc.send_signal(signal.SIGINT)
    proc.wait(timeout=10)
    os.close(master)
with os.fdopen(os.dup(master)) as lines:
    url=next(line.strip() for line in lines if line.startswith('http') and 'owner JSON' not in line)
pw=sync_playwright().start()
b=pw.chromium.launch(executable_path='/usr/bin/chromium',args=['--disable-background-networking'])
atexit.register(pw.stop)
atexit.register(b.close)
p=b.new_page(viewport={'width':360,'height':780},permissions=['clipboard-read','clipboard-write'])
p.set_default_timeout(12000)
p.goto(url)
print("Chromium",b.version)
btn=lambda n:p.get_by_role('button',name=n,exact=True)
def click(n):
    btn(n).click()
def shot(name):
    assert p.evaluate('document.documentElement.scrollWidth <= innerWidth')
    p.screenshot(path=name+'.png')
    print(name, p.viewport_size)
def reopen(value):
    p.reload()
    click('记一件事')
    expect(t).to_have_value(value)
    print("刷新后重开，字符数",len(t.input_value()))
task=p.get_by_role('article').filter(has_text='查找内容相同的文件')
expect(task).to_be_visible(timeout=30000)
print(p.locator("body").aria_snapshot())
shot("reopened")
task.dblclick()
p.wait_for_timeout(1200)
print(p.locator("body").aria_snapshot()[:1300])
shot("reopened-detail")

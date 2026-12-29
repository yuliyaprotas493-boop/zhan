"""Additional interactions on a new local project, independent of the sealed run."""
import io
import re
import sys
from urllib.parse import urlsplit

from PIL import Image
from localui import session, expect


def button(name):
    return page.get_by_role('button', name=name, exact=True)


def blank():
    for width in (360, 320):
        page.set_viewport_size(dict(width=width, height=740))
        button('打开快捷轮盘').tap()
        button('全局').tap()
        expect(page.get_by_role('heading', name='全局', exact=True)).to_be_visible()
        area = page.get_by_role('main')
        page.wait_for_timeout(700)
        link = area.locator('button:visible,a:visible,[role=button]:visible,[role=link]:visible').first
        expect(link).to_be_in_viewport()
        box = link.bounding_box()
        page.screenshot(path=f'global-{width}.png')
        print(width, repr(area.inner_text()), box)
        assert box['x'] >= -1 and box['x']+box['width'] <= width+1
        assert box['y'] >= 0 and box['y']+box['height'] <= 741
        if width == 360:
            link.tap()
        else:
            link.focus()
            page.keyboard.press('Enter')
        expect(page.get_by_role('heading', name='任务', exact=True)).to_be_visible()
        expect(button('说说我的想法')).to_be_visible()
        expect(page.get_by_role('banner')).to_contain_text(re.compile(r'0\s*项'))
        print('Returned via', 'tap' if width == 360 else 'Enter', 'to empty task view')


def theme():
    def colors(scheme, label):
        page.emulate_media(color_scheme=scheme)
        page.wait_for_timeout(800)
        assert page.evaluate("matchMedia('(prefers-color-scheme: dark)').matches") == (scheme == 'dark')
        expect(button('说说我的想法')).to_be_visible()
        image = Image.open(io.BytesIO(page.screenshot(path=label+'.png'))).convert('L')
        values = [image.getpixel(p) for p in [(461, 110), (690, 700)]]
        print(label, scheme, 'card, background', values)
        return values
    night = colors('dark', 'system-night')
    day = colors('light', 'system-day')
    assert max(night) < 130 and min(day) > 150
    button('菜单与对话').click()
    button('深色').click()
    if button('深色').is_visible():
        page.keyboard.press('Escape')
    samples = [colors(c, 'deep-'+str(i)) for i,c in enumerate(('light','dark','light'))]
    assert max(samples[0]) < 130 and samples.count(samples[0]) == len(samples)
    button('菜单与对话').click()
    button('重置布局').click()
    page.keyboard.press('Escape')
    page.wait_for_timeout(2100)
    assert colors('light','reset-light') == day
    assert colors('dark','reset-dark') == night
    button('菜单与对话').click()
    button('深色').click()
    page.keyboard.press('Escape')
    assert colors('light','same-choice') == night


if not __debug__:
    raise SystemExit('assertions required')
with session() as page:
    expect(button('说说我的想法')).to_be_visible()
    origin = urlsplit(page.url).netloc
    events = []
    page.on('request', lambda req: events.append((req.method,req.resource_type))
            if req.method not in ('GET','HEAD','OPTIONS') or urlsplit(req.url).netloc != origin else None)
    page.on('pageerror', lambda err: events.append('error'))
    try:
        name = sys.argv[1]
        print(name, page.context.browser.version)
        {'blank':blank,'theme':theme}[name[:-2]]()
    finally:
        print('Unexpected requests or page errors', events)
    assert not events

# Capture the bytes written by 87f4447, including default and explicit light.
# Transfer only this preference to isolated new candidate browser contexts.
def legacy():
    import json, signal, subprocess, tempfile
    from pathlib import Path
    from playwright.sync_api import sync_playwright
    key = 'muse_workbench_v9_layout'
    with session('../zhan-local') as old:
        def read():
            return old.evaluate('key=>localStorage.getItem(key)', key)
        def click(name):
            old.get_by_role('button', name=name, exact=True).click()
            old.wait_for_timeout(350)
        captured={'default':read()}
        click('菜单与对话')
        for token, label in [('dark','深色'), ('paper','暖纸'), ('light','浅色')]:
            click(label)
            captured[token]=read()
            assert json.loads(captured[token])['theme']==token
        assert captured['default']==captured['light']
        print('Original initial and explicit light records are identical')
    with tempfile.TemporaryDirectory() as tmp:
        data=Path(tmp)/'data'
        proc=subprocess.Popen([sys.executable,'-B','zhan-local/start.py','--port','0','--data',data],
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            url=proc.stdout.readline().split()[0]
            assert urlsplit(url).hostname=='127.0.0.1'
            owner=json.loads((data/'work/.owner').read_text())
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path='/usr/bin/chromium',args=['--disable-background-networking'])
                for token in ('light','dark','paper'):
                    scheme='light' if token=='dark' else 'dark'
                    view=browser.new_page(viewport=dict(width=1280,height=844),color_scheme=scheme)
                    view.set_default_timeout(5000)
                    view.route('**/*',lambda route:route.continue_() if urlsplit(route.request.url).netloc==urlsplit(url).netloc
                               and owner not in route.request.url else route.abort())
                    view.add_init_script('localStorage.setItem('+json.dumps(key)+','+json.dumps(captured[token])+')')
                    view.goto(url)
                    view.get_by_label('菜单与对话').click()
                    view.get_by_placeholder('输入连接密钥').fill(owner)
                    view.get_by_role('button',name='连接',exact=True).click()
                    expect(view.get_by_role('button',name='说说我的想法',exact=True)).to_be_visible()
                    observed=[]
                    for mode in (scheme, 'dark' if scheme=='light' else 'light'):
                        view.emulate_media(color_scheme=mode)
                        view.wait_for_timeout(750)
                        root=view.locator('.mv9-app').first
                        assert root.get_attribute('data-theme')==token
                        assert json.loads(view.evaluate('key=>localStorage.getItem(key)',key))['theme']==token
                        image=Image.open(io.BytesIO(view.screenshot())).convert('RGB')
                        observed.append([image.getpixel(p) for p in [(461,110),(690,700)]])
                    print('Original preference',token,'card and background after two schemes',observed)
                    assert observed[0]==observed[1]
                    view.close()
                browser.close()
        finally:
            proc.send_signal(signal.SIGINT)
            proc.communicate(timeout=8)
if name=='theme40':
    legacy()
print('PASS')

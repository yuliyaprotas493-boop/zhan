"""Fresh browser profiles only. Record colors and non-sensitive UI preferences."""
from contextlib import contextmanager
import io
import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

from PIL import Image
from playwright.sync_api import sync_playwright, expect
from frozen import SERVICE, PACKAGE, unpack

assert __debug__


@contextmanager
def server(kit, port=0):
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / 'data'
        proc = subprocess.Popen([sys.executable, '-B', kit / 'start.py', '--port', str(port),
                                 '--data', data], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            line = proc.stdout.readline()
            assert line
            url = line.split()[0]
            assert urlsplit(url).hostname == '127.0.0.1' and (not port or urlsplit(url).port == port)
            yield url, json.loads((data / 'work/.owner').read_text())
        finally:
            proc.send_signal(signal.SIGINT)
            proc.communicate(timeout=10)


def button(p, name):
    return p.get_by_role('button', name=name, exact=True)


@contextmanager
def browser(pw, profile, address, scheme):
    url, key = address
    ctx = pw.chromium.launch_persistent_context(profile, executable_path='/usr/bin/chromium',
        args=['--disable-background-networking'], viewport={'width': 1280, 'height': 844},
        color_scheme=scheme, timezone_id='Asia/Shanghai')
    try:
        p = ctx.pages[0]
        p.set_default_timeout(5000)
        p.route('**/*', lambda r: r.continue_() if urlsplit(r.request.url).netloc == urlsplit(url).netloc
                and key not in r.request.url else r.abort())
        p.goto(url)
        expect(p.get_by_label('菜单与对话')).to_be_visible()
        p.wait_for_timeout(900)
        if not button(p, '说说我的想法').is_visible():
            p.get_by_label('菜单与对话').click()
            code = p.get_by_placeholder('输入连接密钥')
            expect(code.or_(button(p, '断开连接'))).to_be_visible()
            if code.is_visible():
                code.fill(key)
                button(p, '连接').click()
            else:
                p.keyboard.press('Escape')
        expect(button(p, '说说我的想法')).to_be_visible()
        writes = []
        p.on('request', lambda r: writes.append(r.method) if r.method not in ('GET', 'HEAD', 'OPTIONS') else None)
        yield p
        assert not writes
    finally:
        ctx.close()


def change(p, label):
    button(p, '菜单与对话').click()
    choice = button(p, label)
    choice.click()
    expect(choice).to_have_attribute('aria-pressed', 'true')
    p.keyboard.press('Escape')
    expect(button(p, '说说我的想法')).to_be_visible()


def read(p, label, scheme, expected):
    p.emulate_media(color_scheme=scheme)
    p.wait_for_timeout(650)
    assert p.evaluate("matchMedia('(prefers-color-scheme: dark)').matches") == (scheme == 'dark')
    shot = Image.open(io.BytesIO(p.screenshot())).convert('RGB')
    box = shot.crop((460,100,820,735))
    value = max(box.getcolors(360*635))[1]
    shown = p.locator('.mv9-app').get_attribute('data-theme')
    stored = p.evaluate("JSON.parse(localStorage.getItem('muse_workbench_v9_layout') || '{}').theme || null")
    print(label, 'system', scheme, 'theme', shown, 'saved', stored, 'main', value)
    assert shown == expected and value == {'light': (255,255,255), 'dark': (26,28,32), 'paper': (255,253,250)}[expected]
    return stored


with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as prior, sync_playwright() as pw:
    new = unpack(tmp)
    old = unpack(prior, SERVICE, PACKAGE)
    profile = Path(tmp) / 'clean'
    if '--upgrade-only' not in sys.argv:
        with server(new) as addr:
            with browser(pw, profile, addr, 'dark') as p:
                assert read(p, 'clean', 'dark', 'dark') is None
                change(p, '紧凑')
                assert read(p, 'density', 'light', 'light') is None
            with browser(pw, profile, addr, 'dark') as p:
                assert read(p, 'restart auto', 'dark', 'dark') is None
                change(p, '深色')
                assert read(p, 'manual dark', 'light', 'dark') == 'dark'
            with browser(pw, profile, addr, 'light') as p:
                assert read(p, 'restart dark', 'light', 'dark') == 'dark'
                change(p, '暖纸')
                assert read(p, 'paper', 'dark', 'paper') == 'paper'
            with browser(pw, profile, addr, 'dark') as p:
                assert read(p, 'restart paper', 'dark', 'paper') == 'paper'
                change(p, '浅色')
                assert read(p, 'manual light', 'dark', 'light') == 'light'
            with browser(pw, profile, addr, 'dark') as p:
                assert read(p, 'restart light', 'dark', 'light') == 'light'
    legacy = Path(tmp) / 'legacy'
    with server(old) as addr:
        port = urlsplit(addr[0]).port
        with browser(pw, legacy, addr, 'light') as p:
            script = p.locator('script[type=module]').get_attribute('src')
            assert script == './assets/stage-e-genui-e-AjPyC6.js'
            print('Before upgrade', script)
            assert read(p, 'untouched old', 'light', 'light') == 'light'
    with server(new, port) as updated:
        assert addr[0] == updated[0]
        with browser(pw, legacy, updated, 'dark') as p:
            script = p.locator('script[type=module]').get_attribute('src')
            assert script == './assets/stage-e-genui-izwH0a-2.js'
            print('After upgrade', script)
            assert read(p, 'same-origin upgrade without prior user choice', 'dark', 'light') == 'light'
    print('Observed retained legacy light preference. No post-connection writes.')

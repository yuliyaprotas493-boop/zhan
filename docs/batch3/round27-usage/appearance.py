"""Compare screenshots, menu selection and persisted setting in new and upgraded profiles."""
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from PIL import Image
from playwright.sync_api import expect, sync_playwright

from visitor import ARGS, CURRENT, SHA, button, extract, serve

OLD = '3f44a5f43d927a519e400240c518dd72523f984c'
PREVIOUS = '3fee44d52f1207bbc3d3d1c83219864fa1d24bb584eeea2afa533c0dae0c0c02'
CHOICE = {'跟随系统': None, '浅色': 'light', '暖纸': 'paper', '深色': 'dark'}
COLORS = {'light': (255, 255, 255), 'dark': (26, 28, 32), 'paper': (255, 253, 250)}


@contextmanager
def session(pw, profile, address, scheme):
    url, key = address
    ctx = pw.chromium.launch_persistent_context(profile, executable_path='/usr/bin/chromium',
        args=ARGS, viewport={'width': 1366, 'height': 844}, color_scheme=scheme,
        timezone_id='Asia/Shanghai', service_workers='block')
    problems = []
    try:
        p = ctx.pages[0]
        p.set_default_timeout(12000)

        def local(route):
            if urlsplit(route.request.url).netloc == urlsplit(url).netloc and key not in route.request.url:
                return route.continue_()
            problems.append('blocked')
            route.abort()

        ctx.route('**/*', local)
        p.on('pageerror', lambda _: problems.append('pageerror'))
        p.goto(url)
        expect(button(p, '菜单与对话')).to_be_visible()
        p.wait_for_timeout(900)
        if not button(p, '说说我的想法').is_visible():
            button(p, '菜单与对话').click()
            code = p.get_by_placeholder('输入连接密钥')
            expect(code.or_(button(p, '断开连接'))).to_be_visible()
            if code.is_visible():
                code.fill(key)
                button(p, '连接').click()
            else:
                p.keyboard.press('Escape')
        expect(button(p, '说说我的想法')).to_be_visible()
        p.on('request', lambda r: problems.append(r.method) if r.method != 'GET' else None)
        yield p
        assert not problems
    finally:
        ctx.close()


def measure(p, label, system, selected, *, click=False, shot=False, legacy=False):
    p.emulate_media(color_scheme=system)
    p.wait_for_timeout(450)
    assert p.evaluate("matchMedia('(prefers-color-scheme: dark)').matches") == (system == 'dark')
    button(p, '菜单与对话').click()
    if click:
        button(p, selected).click()
    if not legacy:
        expect(button(p, selected)).to_have_attribute('aria-pressed', 'true')
        group = p.get_by_role('group', name='主题')
        expect(group.locator('[aria-pressed=true]')).to_have_count(1)
        expect(button(p, selected)).to_be_in_viewport(ratio=1)
        if shot:
            p.wait_for_timeout(360)
            group.screenshot(path=out/(label + '-menu.png'))
    p.keyboard.press('Escape')
    expect(button(p, '说说我的想法')).to_be_visible()
    p.wait_for_timeout(620)
    rendered = p.locator('.mv9-app').get_attribute('data-theme')
    setting = p.evaluate("JSON.parse(localStorage.getItem('muse_workbench_v9_layout') || '{}').theme || null")
    img = Image.open(BytesIO(p.screenshot())).convert('RGB')
    main = max(img.crop((503,100,863,735)).getcolors(360*635))[1]
    left, right = img.getpixel((10,422)), img.getpixel((1355,422))
    if shot:
        img.save(out/(label+'.png'))
    script = p.locator('script[type=module]').get_attribute('src')
    print(label, script, system, selected, rendered, setting, main, left, right, flush=True)
    rows.append(dict(step=label, script=script, system=system, menu=selected if not legacy else None,
                     theme=rendered, stored=setting, central=main, left=left, right=right))
    assert rendered == (CHOICE[selected] or system) and setting == CHOICE[selected]
    assert main == COLORS[rendered]


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=True)
    rows = []
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp)
        current, old = root / 'new', root / 'old'
        extract(current)
        extract(old, OLD, PREVIOUS)
        with serve(old, sys.executable) as previous:
            port = urlsplit(previous[0]).port
            with session(pw, root / 'upgrade', previous, 'light') as p:
                measure(p, 'legacy', 'light', '浅色', legacy=True)
            with session(pw, root / 'paper', previous, 'dark') as p:
                measure(p, 'legacy-paper', 'dark', '暖纸', click=True, legacy=True)
        with serve(current, sys.executable, options=('--port', str(port))) as updated:
            assert previous[0] == updated[0]
            with session(pw, root / 'fresh', updated, 'dark') as p:
                measure(p, 'new-night', 'dark', '跟随系统', shot=True)
                measure(p, 'new-day', 'light', '跟随系统')
                measure(p, 'manual-night', 'light', '深色', click=True)
            with session(pw, root / 'fresh', updated, 'light') as p:
                measure(p, 'pinned', 'light', '深色')
                measure(p, 'manual-day', 'dark', '浅色', click=True)
                measure(p, 'reset', 'dark', '跟随系统', click=True)
                measure(p, 'follow', 'light', '跟随系统')
            with session(pw, root / 'upgrade', updated, 'dark') as p:
                measure(p, 'upgraded', 'dark', '浅色', shot=True)
                measure(p, 'restore', 'dark', '跟随系统', click=True, shot=True)
            with session(pw, root / 'upgrade', updated, 'light') as p:
                measure(p, 'restart', 'light', '跟随系统')
                measure(p, 'restart-night', 'dark', '跟随系统')
            with session(pw, root / 'paper', updated, 'light') as p:
                measure(p, 'retained', 'light', '暖纸')
                measure(p, 'retained-night', 'dark', '暖纸', shot=True)
            assert len(set(r['script'] for r in rows)) == 2
            assert rows[0]['script'] != rows[2]['script']
    report = dict(revision=CURRENT, sha256=SHA, previous=OLD, previousSha256=PREVIOUS, rows=rows)
    (out / 'appearance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')

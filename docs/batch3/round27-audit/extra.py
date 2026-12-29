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


def grow():
    page.set_viewport_size(dict(width=360, height=740))
    button('菜单与对话').tap()
    button('打开对话 · 创作 · 脉络').tap()
    field = page.get_by_role('region', name='对话空间').get_by_role('textbox')
    field.tap()
    heights = []

    def measure(value):
        expect(field).to_have_value(value)
        expect(field).to_be_focused()
        expect(button('发送')).to_be_in_viewport()
        page.wait_for_timeout(300)
        h, content, offset, top, bottom = field.evaluate("""e => [e.clientHeight,e.scrollHeight,e.scrollTop,
            e.getBoundingClientRect().top,e.getBoundingClientRect().bottom]""")
        print(repr(value), 'height', h, 'content', content, 'scroll', offset, 'bounds', top, bottom)
        assert content <= h+1 and abs(offset) <= 1 and top >= 0 and bottom <= 741
        heights.append(h)
    items = ['绿茶🍵','冰糖','红枣','姜']
    for i, text in enumerate(items):
        if i:
            page.keyboard.press('Shift+Enter')
        page.keyboard.insert_text(text)
        measure('\n'.join(items[:i+1]))
    page.screenshot(path='four-360.png')
    assert heights[-1] > heights[0]
    page.keyboard.press('Control+a')
    page.keyboard.insert_text('盐')
    measure('盐')
    assert abs(heights[0] - heights[-1]) <= 2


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
        {'blank':blank,'grow':grow,'theme':theme}[name[:-2]]()
    finally:
        print('Unexpected requests or page errors', events)
    assert not events
print('PASS')

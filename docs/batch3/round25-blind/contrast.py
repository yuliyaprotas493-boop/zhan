"""Independent controls for the three original Chromium runs."""
import io
from pathlib import Path
import sys

from PIL import Image
from negative import A, T, sealed

n = sys.argv[1]
assert __debug__ and n in ('21', '22', '23')
case = A / ('blind' + n)
sealed(n, case)
sys.path.insert(0, str(case))
from localui import session, expect


def check_space():
    p.set_viewport_size({'width': 360, 'height': 740})
    button('打开快捷轮盘').tap()
    button('全局').tap()
    expect(p.get_by_role('heading', name='全局', exact=True)).to_be_visible()
    p.wait_for_timeout(800)
    area = p.get_by_role('main')
    print('Content', repr(area.inner_text()), 'buttons', area.get_by_role('button').count())
    box = area.bounding_box()
    p.touchscreen.tap(box['x'] + box['width']/2, box['y'] + box['height']/2)
    p.wait_for_timeout(500)
    print('After center tap', p.get_by_role('heading').all_inner_texts())
    if not button('说说我的想法').is_visible():
        button('打开快捷轮盘').tap()
        button('任务').tap()
    expect(button('说说我的想法')).to_be_visible()
    print('Task form reachable', p.get_by_role('banner').inner_text().splitlines())


def check_editor():
    button('菜单与对话').tap()
    button('打开对话 · 创作 · 脉络').tap()
    field = p.get_by_role('region', name='对话空间').get_by_role('textbox')
    field.tap()
    rows = ['一袋梨', '两瓶水', '一块干酪', '米']
    for i, value in enumerate(rows):
        if i:
            p.keyboard.press('Shift+Enter')
        p.keyboard.insert_text(value)
        p.wait_for_timeout(200)
        expect(field).to_have_value('\n'.join(rows[:i+1]))
        expect(button('发送')).to_be_in_viewport()
        print('Lines', i+1, 'height, scrollHeight, scrollTop',
              field.evaluate('e => [e.clientHeight,e.scrollHeight,e.scrollTop]'))
    p.keyboard.press('Control+a')
    p.keyboard.insert_text('茶')
    expect(field).to_have_value('茶')
    p.wait_for_timeout(300)
    print('Replacement height', field.evaluate('e => e.clientHeight'))


def check_theme():
    def read(scheme):
        p.emulate_media(color_scheme=scheme)
        p.wait_for_timeout(700)
        assert p.evaluate("matchMedia('(prefers-color-scheme: dark)').matches") == (scheme == 'dark')
        shot = Image.open(io.BytesIO(p.screenshot())).convert('RGB')
        print(scheme, 'task card, task background', shot.getpixel((461, 110)), shot.getpixel((690, 700)))
    read('dark')
    button('菜单与对话').click()
    button('深色').click()
    if button('深色').is_visible():
        p.keyboard.press('Escape')
    print('Manual dark')
    read('dark')
    read('light')
    read('dark')
    expect(button('说说我的想法')).to_be_visible()


with session(sys.argv[2] if len(sys.argv) > 2 else T / 'zhan-local') as p:
    def button(name):
        return p.get_by_role('button', name=name, exact=True)
    expect(button('说说我的想法')).to_be_visible()
    writes = []
    p.on('request', lambda req: writes.append(req.method) if req.method not in ('GET','HEAD','OPTIONS') else None)
    {'21': check_space, '22': check_editor, '23': check_theme}[n]()
    print('writes', writes)
    assert not writes

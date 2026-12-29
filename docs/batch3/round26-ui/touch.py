"""Touch controls on empty, isolated projects only. Never send or submit."""
from frozen import A, unpack, sealed
import sys
import tempfile
from pathlib import Path

assert __debug__
for num in ('21', '22'):
    sealed(num, A / ('blind' + num))
assert (A / 'blind21/localui.py').read_bytes() == (A / 'blind22/localui.py').read_bytes()
sys.path.insert(0, str(A / 'blind21'))
from localui import session, expect

out = Path(sys.argv[1])
out.mkdir(exist_ok=False)


def inspect(p, width, height):
    p.set_viewport_size({'width': width, 'height': height})
    print(p.context.browser.version, 'touch', width, height)
    def button(name):
        return p.get_by_role('button', name=name, exact=True)
    def shot(tag):
        p.screenshot(path=out / f'{width}-{tag}.png')
    def book():
        button('菜单与对话').tap()
        button('打开对话 · 创作 · 脉络').tap()
        f = p.get_by_role('region', name='对话空间').get_by_role('textbox')
        expect(f).to_be_visible()
        return f
    def home():
        expect(p.get_by_role('heading', name='任务', exact=True)).to_be_visible()
        expect(button('说说我的想法')).to_be_visible()
        expect(p.get_by_role('banner')).to_contain_text('0 项')
    def stats(text, label):
        p.wait_for_timeout(350)
        expect(field).to_have_value(text)
        for b in ['发送', '返回上一页', '带到工作台']:
            expect(button(b)).to_be_in_viewport()
        values = field.evaluate('''e => [e.clientWidth, e.clientHeight, e.scrollHeight, e.scrollTop,
          Math.floor(e.getBoundingClientRect().top), Math.ceil(e.getBoundingClientRect().bottom)]''')
        print(label, 'width height content scroll top bottom', *values)
        assert values[-2] >= 0 and values[-1] <= height
        return values[1:4]
    writes, errors = [], []
    p.on('request', lambda r: writes.append(r.method) if r.method not in ('GET','HEAD','OPTIONS') else None)
    p.on('pageerror', lambda _: errors.append(1))
    home()
    field = book()
    field.tap()
    p.keyboard.insert_text('梨')
    small, _, _ = stats('梨', 'one')
    four = '梨'
    for word in ['豆浆', '茶', '盐']:
        p.keyboard.press('Shift+Enter')
        p.keyboard.insert_text(word)
        four += '\n' + word
    high, content, scroll = stats(four, 'four')
    assert high > small and content <= high+1 and scroll <= 1
    shot('four')
    more = '\n虾\n白菜\n鸡蛋\n蒜\n姜\n醋\n🥦\n葱'
    p.keyboard.insert_text(more)
    tall, content, bottom = stats(four+more, 'twelve')
    assert tall == high and content > tall and bottom > 0
    shot('twelve')
    p.keyboard.press('Control+Home')
    padding = field.evaluate('e => parseFloat(getComputedStyle(e).paddingTop)')
    assert stats(four+more, 'start')[2] <= padding
    shot('first')
    p.keyboard.press('Control+End')
    assert stats(four+more, 'end')[2] >= bottom-1
    wrapped = '小番茄和绿叶菜' * 5
    p.keyboard.press('Control+a')
    p.keyboard.insert_text(wrapped)
    assert stats(wrapped, 'wrapped')[0] > small
    p.keyboard.press('Control+a')
    p.keyboard.insert_text('草稿未发送')
    assert stats('草稿未发送', 'short')[0] == small
    button('返回上一页').tap()
    home()
    for cycle in (1, 2):
        button('打开快捷轮盘').tap()
        button('全局').tap()
        expect(p.get_by_role('heading', name='全局', exact=True)).to_be_visible()
        area = p.get_by_role('main')
        expect(area).to_contain_text('这里还没有可查看的成果')
        target = area.get_by_role('button', name='回到任务', exact=True)
        expect(target).to_be_in_viewport()
        p.wait_for_timeout(400)
        if cycle == 1:
            shot('global')
        print('cycle', cycle, 'return button', target.bounding_box())
        target.tap()
        home()
    expect(book()).to_have_value('草稿未发送')
    button('返回上一页').tap()
    home()
    print('Draft retained, task count 0, writes', writes, 'page errors', len(errors))
    assert not writes and not errors


with tempfile.TemporaryDirectory() as tmp:
    kit = unpack(tmp)
    for w,h in [(320,640), (430,932)]:
        with session(kit) as page:
            inspect(page,w,h)
print('PASS')

"""Additional observations on isolated, disposable copies. No change to original tests."""
import json
import sys
from urllib.parse import urlsplit
from negative import A, T

n = sys.argv[1]
assert n in ('18', '19', '20')
repo = T / ('baseline-' + n)
sys.path.insert(0, str(repo))
from localui import session, expect

with session(T / 'zhan-local') as p:
    writes = []
    p.on('request', lambda r: writes.append((r.method, urlsplit(r.url).path))
         if r.method not in ('GET', 'HEAD', 'OPTIONS') else None)
    def button(label):
        return p.get_by_role('button', name=label, exact=True)

    if n == '18':
        p.get_by_role('heading', name='任务', exact=True).click()
        p.keyboard.press('/')
        p.wait_for_timeout(450)
        search = p.get_by_role('searchbox', name='搜索工作台')
        print('slash', search.is_visible(), p.evaluate('document.activeElement.tagName'))
        p.get_by_label('菜单与对话').click()
        search.click()
        p.keyboard.insert_text('甲')
        p.keyboard.press('/')
        p.keyboard.insert_text('乙')
        expect(search).to_have_value('甲/乙')
        print('manual search with slash', search.input_value())
    elif n == '19':
        p.get_by_label('菜单与对话').click()
        button('成员名册').click()
        top = button('查看本项目执行成员 ↓')
        top.click()
        p.wait_for_timeout(900)
        controls = p.locator('button, a, input, [role=button], [tabindex]').evaluate_all("""xs=>xs
          .filter(x=>x.checkVisibility() && x.getBoundingClientRect().bottom > 0
            && x.getBoundingClientRect().top < innerHeight)
          .map(x=>[x.tagName,x.getAttribute('aria-label'),x.innerText,x.title])""")
        print('visible controls', json.dumps(controls, ensure_ascii=False))
        expect(top).not_to_be_in_viewport()
        button('文件核验员 2').hover()
        p.mouse.wheel(0, -5000)
        expect(top).to_be_in_viewport()
        expect(button('个人决策大脑')).to_be_in_viewport()
        print('wheel returned to start')
    else:
        button('说说我的想法').click()
        box = p.get_by_role('textbox', name='你想办成什么？')
        for base, tail in [('行' * 1024, '多'), ('🙂' * 1024, '再想')]:
            box.fill(base + tail)
            label = p.get_by_text('超出 ' + str(len(tail)) + ' 字', exact=True)
            label.click()
            p.wait_for_timeout(400)
            expect(box).to_have_value(base + tail)
            print('tail', tail, 'expected', [len(s.encode('utf-16-le')) // 2 for s in (base, base + tail)],
                  'observed', box.evaluate('e=>[e.selectionStart,e.selectionEnd]'),
                  'focused', box.evaluate('e=>e===document.activeElement'))
    print('writes', writes)
    assert not writes

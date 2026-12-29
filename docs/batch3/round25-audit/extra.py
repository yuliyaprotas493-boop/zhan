"""Additional keyboard, navigation and Unicode controls on an isolated trial build."""
import re
import sys
from localui import session, expect, urlsplit


def search(p):
    field = p.get_by_role('searchbox', name='搜索工作台')
    title = p.get_by_role('heading', name='任务', exact=True)
    title.click()
    for combo in ('Control+/', 'Alt+/'):
        p.keyboard.press(combo)
        p.wait_for_timeout(250)
        expect(field).not_to_be_visible()
    print('Modified slash left search closed')
    for word in ('独审', '下周'):
        title.click()
        p.keyboard.press('/')
        expect(field).to_be_focused()
        expect(field).to_have_value('')
        p.keyboard.insert_text(word)
        p.keyboard.press('/')
        p.keyboard.insert_text('甲')
        expect(field).to_have_value(word+'/甲')
        p.keyboard.press('Escape')
        expect(field).not_to_be_visible()
        expect(title).to_be_visible()
        print('Opened, typed and dismissed',word+'/甲')
    p.get_by_role('button', name='说说我的想法').click()
    box = p.get_by_role('textbox', name='你想办成什么？')
    box.fill('新想法')
    p.keyboard.press('/')
    p.keyboard.insert_text('草稿')
    expect(field).not_to_be_visible()
    expect(box).to_be_focused()
    expect(box).to_have_value('新想法/草稿')
    print('Slash in draft preserved', box.input_value())
    p.screenshot(path='draft.png')


def top(p):
    def button(label):
        return p.get_by_role('button', name=label, exact=True)
    p.get_by_label('菜单与对话').click()
    button('成员名册').click()
    first = button('个人决策大脑')
    start = button('查看本项目执行成员 ↓')
    panel = p.get_by_role('region', name='成员与职责')
    for width in (1280,390):
        p.set_viewport_size(dict(width=width,height=844))
        expect(first).to_be_in_viewport()
        start.click()
        expect(start).not_to_be_in_viewport()
        expect(button('文件核验员 2')).to_be_in_viewport()
        p.wait_for_timeout(600)
        before = panel.evaluate('e=>e.scrollTop')
        choices = panel.get_by_role('button',name=re.compile('顶|开头|常设|回到最上|向上|↑|起始|回到上方'))
        back, = [x for x in choices.all() if x.is_visible()]
        expect(back).to_be_in_viewport()
        p.screenshot(path=f'jump-{width}.png')
        back.click()
        expect(start).to_be_in_viewport()
        expect(first).to_be_in_viewport()
        p.wait_for_timeout(600)
        after = panel.evaluate('e=>e.scrollTop')
        print(width,back.inner_text(),'scrollTop',before,'->',after)
        assert before>after and after>=0
        first.click()
        button('返回成员名册').click()
        expect(first).to_be_in_viewport()
        print(width,'profile, return and first seat available')
        p.screenshot(path=f'first-{width}.png')


def excess(p):
    def units(text):
        return len(text.encode('utf-16-le'))//2
    p.get_by_role('button',name='说说我的想法').click()
    box = p.get_by_role('textbox', name='你想办成什么？')
    for n,(base,tail) in enumerate([('行'*1024,'多'),('🙂'*1024,'再想'),
            ('甲'*1023+'😀','🌿乙'),('字\n'*512,'\n好🙂')]):
        box.fill(base)
        expect(p.get_by_text('还剩 0 字', exact=True)).to_be_visible()
        box.fill(base+tail)
        label=p.get_by_text('超出 '+str(len(tail))+' 字',exact=True)
        label.click()
        expect(box).to_have_value(base+tail)
        expect(box).to_be_focused()
        actual=box.evaluate('e=>[e.selectionStart,e.selectionEnd]')
        print(n,repr(tail),'offsets',actual)
        assert actual==[units(base),units(base+tail)]
        if n==2: p.screenshot(path='emoji.png')
        p.keyboard.press('Backspace')
        expect(box).to_have_value(base)
        expect(p.get_by_text('还剩 0 字',exact=True)).to_be_visible()
        expect(label).not_to_be_visible()
    print('Backspace removed only selected text on all four drafts')


if __name__=='__main__':
    if not __debug__: raise SystemExit('assertions required')
    with session() as p:
        print(p.context.browser.version,p.viewport_size)
        writes,external,errors=[],[],[]
        def monitor(r):
            url=urlsplit(r.url)
            if url.netloc!=urlsplit(p.url).netloc: external.append(url.scheme)
            if r.method not in ('GET','HEAD','OPTIONS'): writes.append((r.method,url.path))
        p.on('request',monitor)
        p.on('pageerror',lambda e:errors.append(str(e)))
        try:
            dict(search37=search,top37=top,excess37=excess)[sys.argv[1]](p)
        finally:
            print('Writes',writes,'external',external,'page errors',errors)
        assert not writes and not external and not errors
    print('PASS')

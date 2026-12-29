"""Additional checks. Run inside the empty trial area with localui.py on PYTHONPATH."""
from localui import session,expect,sys
job=sys.argv[1]
with session('zhan-local') as p:
    def b(t):return p.get_by_role('button',name=t,exact=True)
    posts=[]
    p.on('request',lambda q:posts.append(q.url.split('?')[0].split('/')[-1]) if q.method=='POST' else None)
    if job.startswith('fold'):
        b('菜单与对话').click()
        b('成员名册').click()
        bots=p.locator('section[aria-label="常驻 BOT"]')
        button=bots.get_by_role('button')
        expect(button.first).to_be_visible()
        original=button.all_inner_texts()
        assert len(original)>1
        toggle=bots.locator('summary')
        toggle.click()
        expect(button).to_have_count(0)
        b('项目汇总负责人').click()
        expect(b('返回成员名册')).to_be_visible()
        b('返回成员名册').click()
        expect(button).to_have_count(0)
        toggle.press('Enter')
        expect(button.first).to_be_visible()
        assert original==button.all_inner_texts() and not posts
        print('Opened next group profile while collapsed. Full roster restored',len(original),'writes',posts)
    if job.startswith('ctrl'):
        b('说说我的想法').click()
        box=p.get_by_role('textbox')
        box.press('Control+Enter')
        expect(box).to_be_visible()
        val='自己去看海🙂'
        box.fill(val)
        box.press('Control+Shift+Enter')
        assert not posts
        box.fill(val)
        box.press('Control+Enter')
        expect(b('修改想法')).to_be_visible()
        expect(p.get_by_role('dialog')).to_contain_text(val)
        expect(p.get_by_role('dialog')).to_contain_text('未开始执行')
        p.wait_for_timeout(500)
        assert len(posts)==1,posts
        print('Blank, modified key ignored. Shortcut',posts)
        b('返回').click()
        b('记一件事').click()
        box.fill('用鼠标提交')
        b('仅讨论').click()
        expect(p.get_by_role('dialog')).to_contain_text('用鼠标提交')
        expect(p.get_by_role('dialog')).to_contain_text('未开始执行')
        assert len(posts)==2 and posts[0]==posts[1]
        print('Mouse control, same endpoint',posts)
    if job.startswith('show'):
        for title, options, idx in [('今天午餐',['饭团','馒头'],1),('回家路线',['沿河','过桥'],0)]:
            b('记一件事').click()
            p.get_by_role('textbox').fill(title)
            b('仅讨论').click()
            for opt in options:
                b('添加做法').click()
                p.get_by_role('textbox').fill(opt)
                b('加入比较').click()
                expect(p.get_by_text(opt,exact=True)).to_be_visible()
            b('考虑这个').nth(idx).click()
            expect(p.get_by_text('这次倾向于',exact=False)).to_contain_text(options[idx])
            b('记下这次选择').click()
            expect(b('记录实际结果')).to_be_visible()
            b('返回').click()
            expect(p.get_by_text('有了选择',exact=False)).to_be_visible()
        count=len(posts)
        for title,yes,no in [('今天午餐','馒头','饭团'),('回家路线','沿河','过桥')]:
            row=p.get_by_role('main').get_by_role('button').filter(has_text=title)
            expect(row).to_have_count(1)
            expect(row).to_contain_text(yes)
            assert no not in row.inner_text()
            print('Choice',row.inner_text())
        assert count==len(posts)
        p.screenshot(path='alternate.png')

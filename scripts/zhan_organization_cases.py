"""Installed Chromium cases. Run via test_zhan_organization_browser.py."""
import json
import re

from playwright.sync_api import expect


def offline(ui):

    def write(text):
        ui.inp.fill(text)
        ui.tap('存为本机笔记')

    def commit(text):
        write(text)
        expect(ui.log).to_contain_text(text, timeout=25000)
        expect(ui.inp).to_have_value('')

    # Abort transport before send or after a real successful commit. Never fabricate a reply.
    def drop(committed):
        def once(route):
            if committed:
                r = route.fetch(max_redirects=0)
                assert r.ok
            route.abort()
        ui.p.route(ui.origin + '/api/stage-e/dialogue',
                   lambda r: r.fallback() if r.request.method != 'POST' else once(r))

    def recover():
        ui.p.unroute(ui.origin + '/api/stage-e/dialogue')

    d = ui.api('directory')
    assert len(d['bots']) == 14 and len(d['seats']) == 7 and all((x['incumbent'] is None for x in d['seats']))
    ui.row['botCount'] = len(d['bots'])
    ui.row['seatCount'] = len(d['seats'])
    assert ui.usage()['model'] is None
    expect(ui.btn('BOT')).to_be_visible()
    if not ui.fresh:
        ui.tap('和Muse对话')
        expect(ui.log).to_contain_text('记得带标签')
        ui.shot('reopened')
        ui.leave()
        ui.tap('进入群聊 邻里交流')
        expect(ui.log).to_contain_text('准备书架')
        ui.shot('reopened-group')
        return
    ui.shot('org')
    ui.tap('BOT')
    expect(ui.p.locator('.org-home .org-contact')).to_have_count(14)
    expect(ui.p.locator('.org-roster-state')).to_contain_text('尚未连接模型，未连接外部成员')
    ui.shot('directory')
    ui.tap('找人或话题')
    ui.p.get_by_role('searchbox', name='查找组织与对话').fill('额度与账本')
    expect(ui.p.locator('.org-home .org-contact')).to_have_count(1)
    ui.tap('户部的档案')
    expect(ui.p.get_by_role('region', name='成员档案')).to_contain_text('财政')
    ui.shot('profile')
    ui.tap('记笔记 · 查职责')
    expect(ui.p.locator('.room-title')).to_contain_text('户部')
    ui.tap('查成员职责')
    expect(ui.log).to_contain_text('账本')
    ui.shot('record')
    ui.inp.fill('咨询额度的草稿')
    ui.leave()
    ui.tap('最近')
    ui.tap('和Muse对话')
    expect(ui.inp).to_have_value('')
    commit('记得带标签')
    ui.tap('记得带标签', ui.log)
    ui.tap('引用', ui.log)
    ui.inp.fill('我想选择手写标签')
    ui.shot('quoted')
    ui.leave()
    ui.tap('和户部对话')
    expect(ui.inp).to_have_value('咨询额度的草稿')
    expect(ui.btn('取消引用')).to_have_count(0)
    ui.inp.fill('')
    ui.leave()
    ui.tap('和Muse对话')
    expect(ui.inp).to_have_value('我想选择手写标签')
    ui.tap('存为本机笔记')
    expect(ui.log).to_contain_text('手写标签')
    ui.tap('我想选择手写标签', ui.log)
    ui.tap('放进创作', ui.log)
    writer = ui.p.get_by_role('textbox', name='创作文稿')
    expect(writer).to_have_value('我想选择手写标签')
    writer.fill('小区交换会\n我想选择手写标签')
    with ui.p.expect_download() as receive:
        ui.tap('下载')
    assert receive.value.path().read_text() == '小区交换会\n我想选择手写标签'
    ui.shot('write')
    ui.tap('带回对话')
    expect(ui.inp).to_have_value('小区交换会\n我想选择手写标签')
    ui.p.wait_for_timeout(700)
    ui.p.reload(wait_until='commit')
    ui.p.get_by_role('button', name='继续编辑草稿').first.click()
    expect(ui.inp).to_have_value('小区交换会\n我想选择手写标签')
    ui.shot('recovered')
    ui.inp.fill('')
    ui.tap('创作')
    expect(writer).to_have_value('小区交换会\n我想选择手写标签')
    writer.fill('')
    ui.tap('对话')
    drop(committed=True)
    write('确认送达一次')
    expect(ui.btn('核对原消息')).to_be_visible(timeout=30000)
    recover()
    ui.leave()
    ui.tap('和户部对话')
    ui.inp.fill('户部这份草稿不能覆盖原回执')
    ui.p.wait_for_function("() => !!sessionStorage.getItem('zhan.v9.book.reload')")
    endpoint=ui.origin+'/api/stage-e/session/draft-key'
    ui.p.route(endpoint,lambda r:r.abort())
    ui.p.reload(wait_until='commit')
    expect(ui.btn('重试恢复草稿')).to_be_visible(timeout=30000)
    expect(ui.inp).to_have_count(0)
    expect(ui.btn('和Muse对话')).to_have_count(0)
    assert ui.p.evaluate("!!sessionStorage.getItem('zhan.v9.book.reload')")
    ui.shot('preserved')
    ui.p.unroute(endpoint)
    ui.tap('重试恢复草稿')
    expect(ui.p.get_by_role('button',name='核对未确认的消息').first).to_be_visible(timeout=30000)
    ui.tap('和户部对话')
    expect(ui.inp).to_have_value('户部这份草稿不能覆盖原回执')
    ui.row['multiDraftRecovered']=True
    commit('其他人的记录')
    ui.leave()
    ui.p.get_by_role('button', name='核对未确认的消息').first.click()
    ui.tap('核对原消息')
    expect(ui.inp).to_have_value('')
    expect(ui.log.get_by_text('确认送达一次', exact=True)).to_have_count(1)
    ui.row['confirmedCopies'] = ui.log.get_by_text('确认送达一次', exact=True).count()
    ui.shot('confirmed')
    drop(committed=False)
    write('保留未送出的文字')
    expect(ui.btn('核对原消息')).to_be_visible(timeout=30000)
    recover()
    ui.tap('核对原消息')
    expect(ui.btn('核对原消息')).to_have_count(0)
    expect(ui.inp).to_have_value('保留未送出的文字')
    expect(ui.log).not_to_contain_text('保留未送出的文字')
    ui.row['unsentDraftRetained'] = ui.inp.input_value() == '保留未送出的文字'
    ui.shot('missing')
    ui.inp.fill('')
    ui.prepare_group('邻里交流', '礼部')
    ui.tap('进入群聊', ui.dialog)
    commit('准备书架')
    ui.shot('group')
    ui.tap('脉络')
    ui.shot('trace')
    ui.tap('对话')
    ui.leave()
    ui.tap('蜂群')
    ui.tap('发起蜂群研讨')
    goal = ui.dialog.get_by_role('textbox', name='蜂群目标')
    goal.fill('设计交换会物料，预算三百元')
    expect(ui.btn('开始研讨', ui.dialog)).to_be_disabled()
    ui.shot('draft-crew')
    ui.tap('如何连接本机模型', ui.dialog)
    ui.shot('engine')
    ui.tap('返回', ui.dialog)
    expect(goal).to_have_value('设计交换会物料，预算三百元')
    ui.shot('back-to-crew')
    ui.row['backToSwarmDraft']=True
    ui.tap('清空', ui.dialog)
    ui.tap('返回', ui.dialog)
    ui.tap('最近')
    ui.tap('记一件事')
    wish = ui.p.locator('#wish')
    wish.fill('周末要提前看一下天气')
    ui.tap('写给 Muse')
    expect(ui.inp).to_have_value('周末要提前看一下天气')
    ui.leave()
    ui.menu('工程项目')
    expect(ui.btn('回到对话')).to_be_visible()
    ui.shot('draft-guard')
    ui.tap('回到对话')
    expect(ui.inp).to_have_value('周末要提前看一下天气')
    ui.inp.fill('')
    ui.leave()
    ui.tap('菜单与对话')
    ui.shot('drawer')


def manage(ui):
    skill = ui.p.locator('section[aria-label=技能库]')
    caption = ui.p.locator('.room-title')
    name = '旧书交换活动 · 工作分配'
    alias = '社区通知'
    private = '留给自己的两句话，不要传给别人'
    msg = '每位带书的邻居可以带一位朋友。'

    def review():
        ui.tap('历史')
        ui.tap('查看归档', ui.dialog)
        ui.tap('进入群聊 ' + alias, ui.dialog)
        expect(caption).to_contain_text(alias)
        expect(ui.inp).not_to_be_editable()
        expect(ui.log).to_contain_text(msg, timeout=20000)
        expect(ui.log).not_to_contain_text(private)

    def organize(label):
        with ui.p.expect_response('**/dialogue/organize') as rec:
            ui.tap(label, ui.dialog)
        assert rec.value.ok
        return rec.value.json()['rooms'][0]
    if not ui.fresh:
        ui.p.emulate_media(color_scheme='dark')
        review()
        ui.shot('archive-restored')
        ui.tap('恢复话题')
        expect(ui.inp).to_be_editable(timeout=25000)
        ui.inp.fill('补充：图书角可以现场借阅。')
        ui.tap('存为本机笔记')
        expect(ui.log).to_contain_text('图书角可以现场借阅', timeout=25000)
        saved = ui.api('dialogue')['rooms']
        assert len(saved) == 1 and saved[0]['title'] == name and (saved[0]['alias'] == alias) and (saved[0]['revision'] == 2)
        assert not saved[0]['pinned'] and (not saved[0]['archived'])
        assert not ui.usage()['used']
        ui.shot('archive-resumed')
        return
    ui.start_chat()
    ui.inp.fill(private)
    ui.leave()
    ui.menu('技能库')
    data = ui.api('dialogue/skills')
    ui.row['catalog'] = len(data['entries'])
    ui.row['bound'] = sum((bool(i['actors']) for i in data['entries']))
    assert data['actionAllowed'] is False and ui.row['catalog'] == 91 and (ui.row['bound'] == 14)
    expect(skill).to_contain_text('账本核对', timeout=24000)
    ui.shot('skills')
    skill.get_by_role('searchbox', name='查找技能').fill('账本')
    skill.locator('button.org-forward').filter(has_text='账本核对').first.click()
    ui.shot('skill')
    ui.tap('向户部起草', skill)
    expect(ui.inp).to_have_value(re.compile('逐项核对预算'))
    expect(caption).to_contain_text('户部')
    assert private not in ui.inp.input_value()
    assert not ui.api('dialogue')['rooms'] and 'dialogue' not in ui.row['posts']
    ui.shot('skill-draft')
    ui.inp.fill('')
    ui.prepare_group(name, '礼部', '兵部')
    ui.p.keyboard.press('Escape')
    expect(ui.dialog).not_to_be_visible()
    ui.tap('新对话')
    ui.tap('发起群聊', ui.dialog)
    expect(ui.dialog.get_by_role('textbox', name='群聊名称')).to_have_value(name)
    expect(ui.dialog.locator('.org-picks button')).to_have_count(3)
    ui.shot('group-draft-resumed')
    ui.tap('进入群聊', ui.dialog)
    expect(caption).to_contain_text(name, timeout=30000)
    target = ui.p.get_by_role('combobox', name='谁来回答')
    target.select_option(label='点名多人')
    choices = ui.p.locator('[aria-label=选择回答成员]')
    expect(choices.locator('button')).to_have_count(3)
    expect(choices.locator('[aria-pressed=true]')).to_have_count(2)
    choices.locator('button').last.click()
    choices.locator('button').first.click()
    expect(choices.locator('[aria-pressed=true]')).to_have_count(2)
    ui.inp.fill(msg)
    ui.shot('select-participants')
    ui.tap('存为本机笔记')
    expect(ui.log).to_contain_text(msg, timeout=24000)
    caption.click()
    ui.tap('修改话题名', ui.dialog)
    ui.dialog.get_by_role('textbox', name='话题名').fill(alias)
    assert organize('保存名称')['alias'] == alias
    boxes = ui.dialog.locator('.org-avatar').all()
    assert boxes and all((box.bounding_box()['width'] == box.bounding_box()['height'] for box in boxes))
    assert organize('置顶话题')['pinned']
    expect(ui.btn('取消置顶', ui.dialog)).to_be_enabled()
    ui.shot('organize')
    archived = organize('归档话题')
    assert archived['archived'] and (not archived['pinned'])
    ui.tap('返回', ui.dialog)
    expect(ui.inp).not_to_be_editable()
    expect(caption).to_contain_text(alias)
    review()
    ui.shot('archived')
    ui.tap('历史')
    ui.dialog.get_by_role('button', name=re.compile('草稿.*Muse')).first.click()
    expect(ui.inp).to_have_value(private)
    assert ui.row['posts'].count('dialogue') == 1
    ui.inp.fill('')


def departments(ui):
    team='工部建设群'
    mine='把移动端的交互和本机集成一起核对。'
    private='自建话题的备忘，周三先看两个版本。'
    title=ui.p.locator('.room-title')

    def read():
        state=ui.api('dialogue')
        assert state['usage']['used']==0 and state['usage']['reserved']==0
        return state['rooms']

    def open_group():
        ui.tap('打开'+team,ui.dialog)
        expect(title).to_contain_text(team,timeout=30000)
        expect(ui.dialog).to_have_count(0,timeout=30000)

    if ui.fresh:
        ui.tap('BOT')
        ui.p.locator('.org-home').get_by_role('button',name=re.compile('^职能群')).tap()
        expect(ui.dialog.locator('.org-line')).to_have_count(7,timeout=30000)
        assert not read()
        ui.shot('department-list')
        search=ui.dialog.get_by_role('searchbox',name='查找职能群')
        search.fill('集成')
        expect(ui.dialog.locator('.org-line')).to_have_count(1)
        expect(ui.dialog).to_contain_text('工部一席、工部二席')
        ui.shot('department-search')
        open_group()
        ui.inp.fill(mine)
        ui.tap('存为本机笔记')
        expect(ui.log).to_contain_text(mine,timeout=30000)
        one=read()
        assert len(one)==1 and one[0]['groupKey'] and one[0]['revision']==1
        ui.shot('department-room')
        ui.prepare_group(team,'工部二席')
        ui.tap('进入群聊',ui.dialog)
        expect(ui.log).not_to_contain_text(mine)
        ui.inp.fill(private)
        ui.tap('存为本机笔记')
        expect(ui.log).to_contain_text(private,timeout=30000)
        ui.tap('新对话')
        ui.dialog.get_by_role('button',name=re.compile('^职能群')).tap()
    else:
        ui.menu('职能群')
    open_group()
    expect(ui.log).to_contain_text(mine,timeout=30000)
    expect(ui.log).not_to_contain_text(private)
    both=read()
    assert len(both)==2 and all(r['title']==team for r in both)
    assert both[0]['people']==both[1]['people'] and sum(bool(r.get('groupKey')) for r in both)==1
    assert not any(r['jobs'] for r in both)
    ui.row['sameNameSeparate']=True
    ui.shot('department-reopened')


def navigation(ui):
    area = ui.p.locator('.room-activity')
    field = ui.aside.get_by_role('searchbox', name='搜索工作台')
    matches = ui.aside.get_by_role('group', name='搜索结果')

    def menu():
        ui.tap('菜单与对话')
        if field.input_value():
            field.fill('')

    def check_day():
        expect(area.locator('.ra-row').first).to_be_visible(timeout=30000)
        with ui.p.expect_download() as report:
            ui.tap('下载今日清单', area)
        text = report.value.path().read_text()
        assert '本机笔记' in text and '整理第' not in text
        ui.row['reportBytes'] = len(text.encode())

    if ui.fresh:
        menu()
        ui.shot('drawer')
        field.fill('任务树')
        expect(matches.locator('button[data-result]')).to_contain_text(['工程项目'])
        # Since the personal queue landed, a dependency search has two
        # destinations even without an engineering project. Exercise the new
        # destination and ensure that an empty book does not invent any jobs.
        own=matches.get_by_text('谁等谁', exact=True)
        expect(own).to_have_count(1)
        own.click()
        jobs=ui.p.get_by_role("region",name="个人任务视图",exact=True)
        expect(ui.btn("谁等谁",jobs)).to_have_attribute("aria-pressed","true")
        expect(jobs).to_contain_text("只存笔记不会产生任务",timeout=22000)
        assert not jobs.locator("article").count()
        ui.shot("empty-tasks")
        menu()
        field.fill('谁在干')
        matches.get_by_text('BOT 与当前回复',exact=True).click()
        expect(ui.btn('BOT')).to_have_attribute('aria-pressed','true')
        expect(ui.p.locator('.org-home .org-contact')).to_have_count(14)
        ui.tap('最近')
        menu()
        field.fill('外观设置')
        matches.get_by_text('外观设置',exact=True).click()
        expect(field).to_have_value('')
        expect(ui.btn('跟随系统',ui.aside)).to_be_focused()
        expect(ui.btn('跟随系统',ui.aside)).to_have_attribute('aria-pressed','true')
        ui.shot('preferences')
        ui.row['searchShortcuts']=True
        ui.tap('暖纸')
        ui.tap('打开对话', ui.aside)
        for i in range(1, 46):
            text = f'交换会第{i:02}次准备 · 整理第{i}批旧书'
            ui.inp.fill(text)
            expect(ui.inp).to_have_value(text, timeout=12000)
            ui.inp.press('Enter')
            expect(ui.log).to_contain_text(text, timeout=30000)
            expect(ui.inp).to_have_value('', timeout=12000)
        ui.row['saved'] = ui.api('dialogue')['rooms'][0]['revision']
        assert ui.row['saved'] == 45
        ui.shot('paper-chat')
        ui.leave()
        menu()
        field.fill('交换会')
        hits = matches.locator('button[data-result]').filter(has_text='交换会第')
        expect(hits).to_have_count(16, timeout=30000)
        expect(hits.first).to_contain_text('第45次')
        ui.tap('更多消息', matches)
        expect(hits).to_have_count(32, timeout=30000)
        field.fill('财政')
        expect(matches).to_contain_text('户部', timeout=30000)
        field.fill('交换会')
        expect(hits).to_have_count(16, timeout=30000)
        expect(hits.first).to_contain_text('第45次')
        field.fill('第01次')
        expect(hits).to_have_count(1, timeout=30000)
        ui.shot('search')
        hits.first.click()
        located = ui.log.locator('.room-turn.located')
        expect(located).to_be_in_viewport(timeout=30000)
        expect(located).to_contain_text('第01次')
        ui.shot('found-early')
        ui.inp.fill('暂存草稿，不要存入记录')
        ui.tap('脉络')
        ui.p.locator('summary').filter(has_text='保存本话题记录').click()
        ui.shot('transcript')
        with ui.p.expect_download(timeout=50000) as report:
            ui.tap('下载 JSON')
        document=report.value.path().read_text()
        assert '暂存草稿' not in document and 'requestId' not in document
        record=json.loads(document)
        rows=record['entries']
        assert record['format']=='zhan-dialogue-v1' and [r['number'] for r in rows]==list(range(1,46))
        assert all(r['text']==f'交换会第{i:02}次准备 · 整理第{i}批旧书' for i,r in enumerate(rows,1))
        with ui.p.expect_download(timeout=50000) as report:
            ui.tap('下载文本')
        body=report.value.path().read_text()
        assert all(r['text'] in body for r in rows) and '暂存草稿' not in body
        ui.row['archive']=dict(records=len(rows),first=rows[0]['number'],last=rows[-1]['number'],privateDraftIncluded=False)
        ui.tap('对话')
        expect(ui.inp).to_have_value('暂存草稿，不要存入记录')
        ui.inp.fill('')
        ui.tap('看后续')
        expect(located).to_contain_text('第22次', timeout=30000)
        ui.tap('回到最新')
        expect(ui.log.get_by_text('交换会第45次准备', exact=False)).to_be_in_viewport(timeout=30000)
        ui.tap('对话工具')
        ui.tap('查消息')
        ui.p.get_by_role('searchbox', name='查找消息').fill('第02次')
        local = ui.p.get_by_role('group', name='本话题的匹配消息')
        local.get_by_role('button').filter(has_text='第02次').click()
        expect(located).to_contain_text('第02次', timeout=30000)
        ui.tap('回到最新')
        ui.tap('脉络')
        ui.p.get_by_role('button', name='活动与用量').first.click()
        check_day()
        ui.tap('更早记录', area)
        expect(area.locator('.ra-row')).to_have_count(45, timeout=30000)
        area.locator('.ra-row').first.click()
        ui.shot('activity')
        ui.tap('回到消息', area)
        expect(located).to_contain_text('第45次', timeout=30000)
        ui.tap('回到最新')
        ui.leave()
        menu()
        ui.tap('深色', ui.aside)
        field.fill('材料对照')
        matches.get_by_role('button').filter(has_text='材料对照').first.click()
        expect(ui.p.locator('.material-compare')).to_be_in_viewport()
        ui.shot('tools-dark')
        ui.tap('返回', ui.p.locator('.material-compare'))
        ui.tap('对话')
        expect(ui.log).to_contain_text('第45次')
        ui.inp.fill('只有我能看到的草稿')
        assert '只有我能看到的草稿' not in ui.p.evaluate('JSON.stringify(sessionStorage)')
        ui.leave()
        expect(ui.p.locator('.org-preview').first).to_contain_text('只有我能看到的草稿')
        # Revoke only the temporary owner's grant, then restore access in the same tab.
        sentinel = ui.home / 'data/zhan/personal/desk/DELIBERATIONS_REVOKED'
        assert sentinel.parent.is_dir() and (not sentinel.exists())
        sentinel.touch(mode=0o600, exist_ok=False)
        try:
            ui.row['revokedStatus'] = ui.p.evaluate("async()=> (await fetch('/api/stage-e/dialogue')).status")
            assert ui.row['revokedStatus'] == 403
            expect(ui.btn('和Muse对话')).to_have_count(0, timeout=45000)
            expect(ui.p.locator('body')).not_to_contain_text('只有我能看到的草稿', timeout=20000)
            expect(ui.inp).to_have_count(0)
            expect(ui.p.locator('body')).not_to_contain_text('交换会第')
            ui.p.wait_for_function("() => !sessionStorage.getItem('zhan.v9.book.reload')", timeout=12000)
            ui.shot('revoked')
        finally:
            sentinel.unlink()
        expect(ui.btn('和Muse对话')).to_be_visible(timeout=60000)
        ui.tap('和Muse对话')
        expect(ui.inp).to_have_value('', timeout=30000)
        expect(ui.log).to_contain_text('交换会第45次', timeout=30000)
        ui.shot('authorized-again')
        assert len(ui.api('dialogue')['rooms']) == 1
        assert ui.row['posts'].count('dialogue') == 45
    else:
        ui.p.keyboard.press('/')
        expect(field).to_be_focused(timeout=30000)
        field.fill('第02次')
        expect(matches).to_contain_text('第02次', timeout=30000)
        field.press('ArrowDown')
        expect(matches.locator('button[data-result]').first).to_be_focused()
        ui.p.keyboard.press('Enter')
        expect(ui.log.locator('.room-turn.located')).to_contain_text('第02次', timeout=30000)
        ui.shot('desktop-recall')
        menu()
        ui.tap('活动与用量', ui.aside)
        check_day()
        ui.shot('desktop-activity')


def branches(ui):
    question = '周六交换会，预算300元，请核对物料并想一句宣传语。'
    title = '周末交换会'
    caption = ui.p.locator('.room-title')
    phrase = '只带入这一句话，暂不执行。'
    branch = '这句我自己改写过，先记在这里'
    previous_note = '不跟过去的前一句'

    def order():
        state = ui.api('dialogue')
        assert state['usage']['used'] == state['usage']['reserved'] == 0
        assert not ui.api('workspaces')['workspaces']
        return state['rooms']

    def check_plan():
        expect(caption).to_contain_text(title, timeout=30000)
        expect(ui.log).to_contain_text('研讨计划', timeout=30000)
        saved = next((t for t in order() if t['kind'] == 'swarm'))
        assert saved['plan'] == question and saved['revision'] == 1 and (not saved['jobs'])
        assert len(saved['people']) == 3 and (not saved['archived'])
        expect(ui.log).to_contain_text(question, timeout=30000)
        expect(caption).to_contain_text('蜂群研讨')
        expect(caption.locator('.org-swarm-mark')).to_be_visible()
        expect(ui.log.locator('.room-answer')).to_have_count(0)

    def note(text):
        ui.inp.fill(text)
        ui.tap('存为本机笔记')
        expect(ui.log).to_contain_text(text, timeout=30000)
        expect(ui.inp).to_have_value('', timeout=30000)
    if not ui.fresh:
        ui.p.emulate_media(color_scheme='dark')
        ui.tap('查看蜂群 ' + title)
        check_plan()
        ui.shot('cold-plan')
        ui.menu('我的标记')
        marks = ui.p.locator('section[aria-label=我的标记]')
        expect(marks.locator('.marked-message')).to_have_count(1, timeout=30000)
        expect(marks).to_contain_text(phrase)
        expect(marks).not_to_contain_text(previous_note)
        marks.locator('.marked-message').click()
        expect(ui.log.locator('.room-turn.located')).to_contain_text(phrase, timeout=30000)
        ui.tap(phrase, ui.log)
        ui.tap('取消收藏', ui.log)
        expect(ui.log.locator('.message-mark')).to_have_count(0, timeout=23000)
        ui.tap('脉络')
        ui.p.locator('.org-forward').filter(has_text='我的标记').first.click()
        expect(ui.p.locator('section[aria-label=我的标记]')).to_contain_text('还没有记录', timeout=24000)
        assert len(order()) == 4
        return
    ui.start_chat()
    note(previous_note)
    note(phrase)
    ui.tap(phrase, ui.log)
    ui.tap('收藏', ui.log)
    expect(ui.log.locator('.message-mark')).to_have_count(1, timeout=24000)
    ui.inp.fill('原话题里还没写完')
    ui.tap(phrase, ui.log)
    ui.shot('actions')
    ui.tap('与Muse另聊这句', ui.log)
    expect(ui.inp).to_have_value(phrase)
    expect(ui.log).not_to_contain_text(previous_note)
    assert len(order()) == 1
    ui.shot('branch')
    # Replacing all text in an offshoot is not an explicit unlink.
    ui.inp.fill('')
    expect(ui.btn('去掉关联')).to_be_visible()
    ui.inp.fill(branch)
    ui.leave()
    ui.tap('菜单与对话')
    ui.aside.get_by_role('searchbox',name='搜索工作台').fill('Muse')
    ui.aside.locator('button[data-result]').filter(has_text='BOT · Muse').first.click()
    expect(ui.log).to_contain_text(previous_note,timeout=30000)
    expect(ui.inp).to_have_value('原话题里还没写完')
    ui.leave()
    ui.menu('历史对话')
    ui.dialog.get_by_role('button',name=re.compile('另聊草稿.*Muse')).click()
    expect(ui.inp).to_have_value(branch)
    expect(ui.log).not_to_contain_text(previous_note)
    note(branch)
    expect(ui.log).not_to_contain_text(phrase)
    expect(caption).to_contain_text('另聊')
    ui.leave()
    expect(ui.btn('打开另聊 Muse')).to_be_visible()
    ui.tap('和Muse对话')
    expect(ui.log).to_contain_text(previous_note,timeout=30000)
    expect(ui.inp).to_have_value('原话题里还没写完')
    expect(ui.log).not_to_contain_text(branch)
    ui.leave()
    ui.tap('打开另聊 Muse')
    expect(ui.log).to_contain_text(branch,timeout=30000)
    expect(ui.log).not_to_contain_text(previous_note)
    ui.row['branchIsolated']=True
    ui.tap('从这条消息另聊 · 查看出处')
    expect(ui.log.locator('.room-turn.located')).to_contain_text(phrase, timeout=30000)
    expect(ui.inp).to_have_value('原话题里还没写完')
    ui.shot('origin')
    ui.inp.fill('')
    ui.tap('回到最新')
    note(question)
    ui.tap(question, ui.log)
    ui.tap('用这句组队', ui.log)
    expect(ui.dialog.get_by_role('textbox', name='蜂群目标')).to_have_value(question)
    ui.dialog.get_by_role('textbox', name='蜂群名称').fill(title)
    expect(ui.dialog.locator('.org-picks')).to_contain_text('户部')
    expect(ui.dialog.locator('.org-picks')).to_contain_text('礼部')
    expect(ui.btn('开始研讨', ui.dialog)).to_be_disabled()
    ui.shot('save-plan')
    ui.tap('保存计划', ui.dialog)
    check_plan()
    ui.shot('plan')
    ui.prepare_group('活动协作', '礼部')
    ui.tap('进入群聊', ui.dialog)
    expect(caption).to_contain_text('活动协作', timeout=30000)
    ui.leave()
    ui.tap('最近')
    expect(ui.p.locator('.org-home .org-team').first).to_be_visible()
    expect(ui.p.locator('.org-home .org-swarm-mark').first).to_be_visible()
    expect(ui.p.locator('.org-home .org-face>.org-avatar').first).to_be_visible()
    ui.shot('three-kinds')
    ui.tap('蜂群')
    expect(ui.p.locator('.org-home')).to_contain_text('待研讨')
    ui.tap('查看蜂群 ' + title)
    check_plan()
    assert len(order()) == 4 and ui.row['posts'].count('dialogue') == 5


HOLD_READ = """() => {
          const read=File.prototype.arrayBuffer;
          File.prototype.arrayBuffer=async function() {
            const data=await read.call(this);
            await new Promise(resolve=>window.finishLocalRead=resolve);
            File.prototype.arrayBuffer=read;
            return data;
          };
        }"""


def pending(ui):
    editor = ui.p.get_by_role('textbox', name='创作文稿')
    ui.start_chat()
    ui.tap('创作')
    editor.fill('先前的正文')
    # Delay the real read without replacing any file bytes.
    ui.p.evaluate(HOLD_READ)
    field = ui.p.locator('input[aria-label="导入文本"]')
    field.set_input_files(dict(name='文件.txt', mimeType='text/plain', buffer='文件里刚导入的内容'.encode()))
    ui.p.wait_for_function('() => !!window.finishLocalRead')
    expect(field).to_be_disabled()
    editor.fill('文件读取期间补上的正文')
    ui.p.evaluate('() => window.finishLocalRead()')
    edited = '文件读取期间补上的正文\n文件里刚导入的内容'
    expect(editor).to_have_value(edited, timeout=20000)
    field.set_input_files(dict(name='超长文件.txt', mimeType='text/plain', buffer=('五' * 30000).encode()))
    expect(ui.p.get_by_text('请选用 UTF-8', exact=False)).to_be_visible()
    expect(editor).to_have_value(edited)
    ui.shot('kept-' + str(ui.width))
    ui.tap('清空文稿')
    ui.tap('取消', ui.p.locator('.room-paper').first)
    expect(editor).to_have_value(edited)
    ui.tap('清空文稿')
    ui.tap('确认清空')
    expect(editor).to_have_value('')
    ui.tap('撤销清空')
    expect(editor).to_have_value(edited)
    if ui.width < 880:
        ui.tap('返回', ui.p.locator('.room-paper').first)
        ui.p.get_by_role('button', name='继续编辑草稿').first.click()
        expect(editor).to_be_in_viewport(timeout=18000)
        expect(editor).to_have_value(edited)
        ui.shot('resume-writing')
    editor.fill('')
    ui.tap('对话')
    label = '一家人周末去哪里'
    ui.prepare_group(label, '礼部')
    expect(ui.dialog.locator('.org-picks button')).to_have_count(2)
    ui.tap('返回', ui.dialog)
    ui.leave()
    expect(ui.btn('继续筹备')).to_be_visible(timeout=30000)
    ui.p.wait_for_timeout(600)
    assert label not in ui.p.evaluate('JSON.stringify(sessionStorage)') and label not in ui.p.evaluate('JSON.stringify(localStorage)')
    ui.p.reload(wait_until='commit')
    ui.tap('继续筹备')
    expect(ui.dialog.get_by_role('textbox', name='群聊名称')).to_have_value(label)
    expect(ui.dialog.locator('.org-picks button')).to_have_count(2)
    ui.shot('resume-meeting-' + str(ui.width))
    ui.tap('清空筹备', ui.dialog)
    expect(ui.dialog.get_by_role('textbox', name='群聊名称')).to_have_value('')
    ui.tap('返回', ui.dialog)
    assert not ui.api('dialogue')['rooms']
    assert 'dialogue' not in ui.row['posts'] and 'dialogue/group' not in ui.row['posts']


def todos(ui):
    first = '核对交换会报名通知'
    second = '准备读者见面会开场白'
    mine = '去物业领取钥匙'
    rows = ui.dialog.locator('.todo-row')
    selector = ui.dialog.get_by_role('combobox', name='按拟请成员筛选')
    task = ui.dialog.locator('li[aria-current=true]')
    form = ui.dialog.get_by_role('textbox', name='待办内容')

    def check_pending(n):
        expect(rows).to_have_count(n, timeout=30000)
        expect(ui.dialog).to_contain_text(f'{n} 项 · 个人备忘，未派发')

    def save(text, member=True):
        form.fill(text)
        if member:
            ui.dialog.get_by_role('combobox',name='拟请成员').select_option(label='拟请礼部')
        ui.tap('保存待办',ui.dialog)
        expect(form).to_have_count(0,timeout=30000)
        expect(ui.dialog.get_by_text(text,exact=True)).to_be_visible()

    def start(title, text):
        ui.prepare_group(title, '礼部')
        ui.tap('进入群聊',ui.dialog)
        expect(ui.p.locator('.room-title')).to_contain_text(title,timeout=30000)
        ui.inp.fill(text)
        ui.tap('存为本机笔记')
        expect(ui.log).to_contain_text(text,timeout=30000)
        ui.tap(text,ui.log)
        ui.tap('记为待办',ui.log)
        expect(form).to_have_value(text)

    if not ui.fresh:
        ui.menu('对话待办')
        check_pending(2)
        expect(ui.dialog).not_to_contain_text(first)
        ui.shot('cold-todos')
        rows.filter(has_text=mine).click()
        expect(task).to_contain_text(mine)
        ui.tap('带入草稿',task)
        expect(ui.inp).to_have_value(mine)
        expect(ui.btn('存为本机笔记')).to_be_enabled()
        return

    ui.start_chat()
    start('周末旧书交换', '周五前发报名通知。')
    save(first)
    ui.tap('返回',ui.dialog)
    start('读者见面会', '开场欢迎一下第一次来的读者。')
    save(second)
    ui.tap('＋ 添加待办',ui.dialog)
    save(mine, member=False)
    ui.tap('返回',ui.dialog)
    ui.leave()
    ui.tap('BOT')
    ui.tap('礼部的档案')
    ui.tap('相关待办',ui.aside)
    check_pending(2)
    expect(selector.locator('option:checked')).to_have_text('拟请礼部')
    expect(ui.dialog).not_to_contain_text(mine)
    ui.shot('todos-by-person')
    rows.filter(has_text=first).click()
    expect(task).to_contain_text(first,timeout=30000)
    ui.shot('todo-located')
    ui.tap('我已处理',task)
    expect(ui.btn('恢复待办',task)).to_be_visible(timeout=30000)
    ui.tap('返回对话待办',ui.dialog)
    check_pending(1)
    expect(rows).to_contain_text(second)
    selector.select_option(label='我来处理')
    expect(rows).to_contain_text(mine)
    ui.tap('返回',ui.dialog)
    ui.leave()
    ui.tap('菜单与对话')
    ui.aside.get_by_role('searchbox',name='搜索工作台').fill('任务')
    ui.aside.locator('button[data-result]').filter(has=ui.p.get_by_text('任务',exact=True)).first.click()
    listing=ui.p.locator('.view-panel .todo-index')
    expect(ui.p.locator('.header-sub')).to_contain_text('2 项待办')
    expect(listing.locator('.todo-row')).to_have_count(2,timeout=30000)
    expect(listing.locator('option:checked')).to_have_text('全部成员和自己')
    expect(ui.p.locator('.wish-welcome')).to_have_count(0)
    ui.shot('task-view')
    listing.locator('.todo-row').filter(has_text=second).click()
    expect(task).to_contain_text(second)
    ui.tap('起草给礼部',task)
    expect(ui.inp).to_have_value(second)
    expect(ui.p.locator('.room-title')).to_contain_text('读者见面会')
    expect(ui.p.get_by_role('combobox',name='谁来回答').locator('option:checked')).to_have_text('@礼部')
    expect(ui.log).not_to_contain_text(second)
    assert ui.row['posts'].count('dialogue') == 2
    ui.shot('draft-original-room')
    ui.p.locator('.room-title').click()
    ui.tap('待办 2',ui.dialog.locator('.rb-tabs'))
    ui.tap('带入草稿',ui.dialog)
    expect(ui.dialog).to_contain_text('原文已保留')
    ui.tap('返回',ui.dialog)
    expect(ui.inp).to_have_value(second)
    ui.row['originalDraftKept']=True


def board(ui):
    label = '周末交换会'
    text = '请在周五前确认旧书交换会的场地。'
    memo = '只用社区活动室，物料预算三百元。'
    task = '周五前向物业核对场地和桌椅'
    talk = ui.p.locator('.room-title')
    route = ui.p.get_by_role('combobox', name='谁来回答')
    memory = ui.dialog.get_by_role('textbox', name='话题约定')
    form = ui.dialog.get_by_role('textbox', name='待办内容')

    def tab(name):
        ui.tap(name, ui.dialog.locator('.rb-tabs'))
        expect(ui.dialog.locator('.room-board')).to_be_visible(timeout=30000)

    def room():
        rooms = ui.api('dialogue')['rooms']
        assert len(rooms) == 1 and rooms[0]['revision'] == 1 and rooms[0]['kind'] == 'group'
        return rooms[0]

    if not ui.fresh:
        ui.tap('进入群聊 '+label)
        expect(ui.log).to_contain_text(text)
        expect(route.locator('option:checked')).to_have_text('负责人 礼部')
        assert room()['lead'] == room()['people'][1]
        talk.click()
        tab('约定')
        expect(memory).to_have_value(memo)
        tab('待办 1')
        ui.shot('cold-board')
        ui.tap('我已处理')
        expect(ui.btn('恢复待办')).to_be_visible(timeout=30000)
        assert room()['todoCount'] == 0
        ui.tap('恢复待办')
        expect(ui.btn('我已处理')).to_be_visible(timeout=30000)
        assert room()['todoCount'] == 1
        ui.tap('我 · 第 1 条原话')
        expect(ui.log.locator('.located')).to_contain_text(text, timeout=30000)
        ui.shot('source')
        return

    ui.start_chat()
    ui.prepare_group(label, '礼部')
    ui.tap('进入群聊',ui.dialog)
    expect(talk).to_contain_text(label,timeout=30000)
    ui.inp.fill('看资料时保留我的文字')
    ui.tap('查看礼部资料',ui.log)
    expect(ui.aside).to_contain_text('成员档案')
    expect(ui.aside).to_contain_text('礼部',timeout=30000)
    ui.shot('profile-from-group')
    ui.tap('回到对话',ui.aside)
    expect(ui.inp).to_have_value('看资料时保留我的文字')
    ui.tap('查看礼部资料',ui.log)
    expect(ui.btn('回到对话',ui.aside)).to_be_visible()
    ui.p.keyboard.press('Escape')
    expect(talk).to_contain_text(label)
    expect(ui.inp).to_have_value('看资料时保留我的文字')
    expect(ui.p.locator(".org-book .book-seg .is-active")).to_have_text("对话")
    ui.inp.fill('@礼 请写通知')
    mention = ui.p.get_by_role('group',name='点名回答')
    expect(mention).to_be_visible()
    expect(ui.btn('存为本机笔记')).to_be_disabled()
    ui.shot('mention')
    ui.tap('礼部',mention)
    expect(ui.inp).to_have_value('请写通知')
    expect(route.locator('option:checked')).to_have_text('@礼部')
    ui.inp.fill('@并不存在 这是原文')
    ui.tap('作为正文',mention)
    expect(ui.inp).to_have_value('@并不存在 这是原文')
    expect(ui.btn('存为本机笔记')).to_be_enabled()
    ui.inp.fill('@Muse 请认真复查')
    expect(mention).to_be_visible()
    expect(ui.btn('存为本机笔记')).to_be_disabled()
    ui.inp.press('Enter')
    expect(ui.inp).to_have_value('@Muse 请认真复查')
    expect(ui.log).not_to_contain_text('请认真复查')
    ui.tap('Muse',mention)
    expect(ui.inp).to_have_value('请认真复查')
    expect(route.locator('option:checked')).to_contain_text('Muse')
    ui.inp.fill(text)
    ui.tap('存为本机笔记')
    expect(ui.log).to_contain_text(text,timeout=30000)
    ui.tap(text,ui.log)
    ui.tap('记为待办',ui.log)
    expect(form).to_have_value(text)
    form.fill(task)
    ui.dialog.get_by_role('combobox',name='拟请成员').select_option(label='拟请礼部')
    ui.p.keyboard.press('Escape')
    talk.click()
    tab('待办')
    expect(form).to_have_value(task)
    def lose_confirmation(route):
        if route.request.post_data_json.get('change',{}).get('type')!='todo':
            return route.fallback()
        assert route.fetch(max_redirects=0).ok
        route.abort()
    endpoint=ui.origin+'/api/stage-e/dialogue/board'
    ui.p.route(endpoint,lose_confirmation)
    ui.tap('保存待办')
    expect(ui.dialog).to_contain_text('暂时无法核对',timeout=30000)
    ui.p.unroute(endpoint)
    ui.tap('刷新',ui.dialog)
    expect(ui.dialog).to_contain_text('没有重复添加',timeout=30000)
    expect(form).to_have_count(0)
    expect(ui.btn('起草给礼部')).to_be_visible(timeout=30000)
    assert room()['todoCount'] == 1
    ui.shot('todo')
    ui.tap('起草给礼部')
    expect(ui.inp).to_have_value(task)
    expect(route.locator('option:checked')).to_have_text('@礼部')
    ui.shot('addressed')
    ui.inp.fill('')
    talk.click()
    tab('约定')
    memory.fill(memo)
    ui.tap('保存约定')
    expect(ui.btn('带入草稿')).to_be_visible(timeout=30000)
    ui.tap('带入草稿')
    expect(ui.inp).to_have_value(memo)
    ui.inp.fill('')
    talk.click()
    tab('交接')
    ui.dialog.get_by_role('combobox',name='新负责人').select_option(label='礼部')
    ui.tap('交接负责人')
    expect(ui.dialog).to_contain_text('Muse → 礼部',timeout=30000)
    expect(ui.dialog).to_contain_text('当前负责人　礼部')
    ui.shot('handoff')
    with ui.p.expect_download() as download:
        ui.tap('下载交接单',ui.dialog)
    handoff = download.value.path().read_text()
    assert all(phrase in handoff for phrase in [task,memo,'第 1 条','当前负责人　礼部']) and text not in handoff
    assert '未派发' in handoff
    ui.row['handoff'] = dict(checks=5,boardVersion=room()['boardVersion'],open=room()['todoCount'])
    assert room()['boardVersion']==3
    ui.tap('返回',ui.dialog)
    ui.leave()
    ui.tap('最近')
    expect(ui.p.locator('.org-pending').first).to_contain_text('待办 1')
    ui.shot('count')
    ui.tap('进入群聊 '+label)
    ui.tap('历史')
    ui.tap('有待办',ui.dialog)
    ui.dialog.locator('.org-forward').filter(has_text=label).click()
    expect(ui.btn('起草给礼部')).to_be_visible(timeout=30000)


def teamwork(ui):
    title,meeting='社区志愿者','周末旧书摊研讨'
    note='群内备忘，暂不对外公布。'
    text='请分别想想公示文案和现场动线。'
    caption=ui.p.locator('.room-title')
    target=ui.p.get_by_role('combobox',name='谁来回答')
    mention=ui.p.get_by_role('group',name='点名回答')
    picks=ui.dialog.locator('.org-picks')
    goal=ui.dialog.get_by_role('textbox',name='蜂群目标')

    def verify():
        rooms=ui.api('dialogue')['rooms']
        assert len(rooms)==2
        group=next(r for r in rooms if r['kind']=='group')
        swarm=next(r for r in rooms if r['kind']=='swarm')
        assert group['lead']==group['people'][1]==swarm['lead']==swarm['people'][0]
        assert set(group['people'])==set(swarm['people']) and len(swarm['people'])==4
        assert [t['text'] for t in ui.api('dialogue/'+group['id'])['turns']]==[note,text]
        assert [t['text'] for t in ui.api('dialogue/'+swarm['id'])['turns']]==[text]

    if not ui.fresh:
        verify()
        ui.tap('查看蜂群 '+meeting)
        expect(ui.log).to_contain_text(text,timeout=30000)
        expect(ui.log).not_to_contain_text(note)
        ui.shot('cold-team')
        return
    ui.start_chat()
    ui.prepare_group(title,'礼部','兵部一席','兵部二席')
    ui.tap('进入群聊',ui.dialog)
    expect(caption).to_contain_text(title,timeout=30000)
    ui.inp.fill(note)
    ui.tap('存为本机笔记')
    expect(ui.log).to_contain_text(note,timeout=30000)
    # Pick recipients before writing a body. A reload must not widen the audience.
    ui.inp.fill('@礼部 @兵部二席 ')
    ui.tap('请礼部、兵部二席回答',mention)
    expect(ui.inp).to_have_value('')
    ui.p.wait_for_timeout(650)
    ui.p.reload(wait_until='commit')
    ui.tap('进入群聊 '+title)
    expect(ui.inp).to_have_value('')
    expect(target.locator('option:checked')).to_have_text('点名多人')
    expect(ui.p.locator('.room-names button[aria-pressed=true]')).to_have_text(['礼部','兵部二席'])
    ui.shot('restored-pair')
    target.select_option(label='分别回答')
    raw='＠礼部、@兵部：'+text
    ui.inp.fill(raw)
    expect(ui.btn('存为本机笔记')).to_be_disabled()
    ui.inp.press('Enter')
    expect(ui.inp).to_have_value(raw)
    ui.shot('which-member')
    ui.tap('兵部二席',mention)
    expect(ui.inp).to_have_value('＠礼部、@兵部二席：'+text)
    ui.tap('请礼部、兵部二席回答',mention)
    expect(ui.inp).to_have_value(text)
    expect(target.locator('option:checked')).to_have_text('点名多人')
    buttons=ui.p.locator('.room-names button[aria-pressed=true]')
    expect(buttons).to_have_text(['礼部','兵部二席'])
    ui.shot('addressed-pair')
    ui.tap('存为本机笔记')
    expect(ui.log).to_contain_text(text,timeout=30000)
    caption.click()
    ui.tap('交接',ui.dialog.locator('.rb-tabs'))
    ui.dialog.get_by_role('combobox',name='新负责人').select_option(label='礼部')
    ui.tap('交接负责人')
    expect(ui.dialog).to_contain_text('Muse → 礼部',timeout=30000)
    ui.p.keyboard.press('Escape')
    expect(ui.dialog).not_to_be_visible()
    expect(caption).to_be_visible()
    caption.click()
    ui.tap('用这组人发起研讨',ui.dialog)
    expect(goal).to_have_value('')
    expect(ui.btn('由礼部负责',picks)).to_have_attribute('aria-pressed','true')
    expect(picks.locator('button')).to_have_count(4)
    ui.tap('清空',ui.dialog)
    ui.tap('返回',ui.dialog)
    ui.tap(text,ui.log)
    ui.tap('用这句组队',ui.log)
    expect(goal).to_have_value(text)
    expect(picks.locator('button')).to_have_count(4)
    expect(ui.btn('由礼部负责',picks)).to_have_attribute('aria-pressed','true')
    ui.tap('重新推荐',ui.dialog)
    ui.tap('沿用「'+title+'」的成员和负责人',ui.dialog)
    expect(goal).to_have_value(text)
    expect(ui.btn('由礼部负责',picks)).to_have_attribute('aria-pressed','true')
    ui.dialog.get_by_role('textbox',name='蜂群名称').fill(meeting)
    assert len(ui.api('dialogue')['rooms'])==1
    ui.shot('reuse-team')
    ui.tap('保存计划',ui.dialog)
    expect(caption).to_contain_text(meeting,timeout=30000)
    expect(ui.log).to_contain_text(text,timeout=30000)
    expect(ui.log).not_to_contain_text(note)
    ui.shot('separate-swarm')
    verify()


def quoting(ui):
    topic = '社区换书'
    body = '周六安排旧书换书摊。'
    follow = '我准备先问礼部。'
    more = '在核对前写的新想法'
    endpoint = ui.origin + '/api/stage-e/dialogue'

    def check():
        rooms = ui.api('dialogue')['rooms']
        assert len(rooms) == 1 and rooms[0]['title'] == topic
        original, quoted, edited = ui.api('dialogue/' + rooms[0]['id'])['turns']
        assert [x['text'] for x in (original, quoted, edited)] == [body, follow, more]
        for item in (quoted, edited):
            assert item['quote']['turn'] == original['id'] and item['quote']['text'] == body
            assert item['quote']['actor'] == 'me'

    if not ui.fresh:
        check()
        ui.tap('进入群聊 ' + topic)
        expect(ui.log.locator('blockquote')).to_have_count(2, timeout=30000)
        ui.shot('restored-quote')
        return

    ui.start_chat()
    ui.prepare_group(topic, '礼部', '兵部')
    ui.tap('进入群聊', ui.dialog)
    ui.inp.fill(body)
    ui.tap('存为本机笔记')
    expect(ui.log).to_contain_text(body, timeout=30000)
    locked = []
    cancel = ui.btn('取消引用')

    def drop_receipt(route):
        if route.request.method != 'POST':
            return route.fallback()
        expect(cancel).to_be_disabled()
        expect(ui.p.get_by_role('combobox', name='谁来回答')).to_be_disabled()
        assert route.request.post_data_json['quote']['actor'] == 'me'
        locked.append(True)
        if len(locked) == 1:
            assert route.fetch(max_redirects=0).ok
        route.abort()

    for i, note in enumerate((follow, '尚未送出')):
        ui.log.get_by_role('button', name=body, exact=True).first.click()
        ui.tap('引用', ui.log)
        expect(cancel).to_be_enabled()
        ui.inp.fill(note)
        ui.p.route(endpoint, drop_receipt)
        ui.tap('存为本机笔记')
        expect(ui.btn('核对原消息')).to_be_visible(timeout=30000)
        ui.p.unroute(endpoint, drop_receipt)
        expect(cancel).to_be_disabled()
        if i:
            ui.inp.fill(more)
        ui.shot('pending-quote-' + str(i))
        ui.tap('核对原消息')
        expect(ui.btn('核对原消息')).to_have_count(0, timeout=30000)
        if not i:
            expect(cancel).to_have_count(0)
            expect(ui.inp).to_have_value('')
            expect(ui.log.get_by_text(follow, exact=True)).to_have_count(1, timeout=30000)
        else:
            expect(cancel).to_be_enabled()
            expect(ui.inp).to_have_value(more)
            ui.tap('存为本机笔记')
            expect(ui.log).to_contain_text(more, timeout=30000)
    assert locked == [True, True]
    ui.row['lockedSends'] = len(locked)
    check()
    ui.shot('confirmed-quote')


def receipts(ui):
    original = '只带这条去分支'
    update = '确认之前先补充这一句'
    seed = '周末办一场集市，先算物料费用'
    endpoint = ui.origin + '/api/stage-e/dialogue'

    def drop(route):
        if route.request.method != 'POST':
            return route.fallback()
        if not route.request.post_data_json.get('planOnly'):
            assert route.fetch(max_redirects=0).ok
        route.abort()

    def check():
        rooms = ui.api('dialogue')['rooms']
        assert sorted((r['kind'],r['revision']) for r in rooms)==[('direct',1),('direct',2),('swarm',1)]
        thread = next(r for r in rooms if r['revision']==2)
        first,second = ui.api('dialogue/'+thread['id'])['turns']
        assert first.get('origin') and first['text']==original
        assert second['text']==update and not second.get('origin')

    if not ui.fresh:
        check()
        ui.tap('查看蜂群 周末集市')
        expect(ui.log).to_contain_text(seed)
        return
    ui.start_chat()
    ui.inp.fill(original)
    ui.tap('存为本机笔记')
    expect(ui.log).to_contain_text(original,timeout=30000)
    ui.tap(original,ui.log)
    ui.tap('与Muse另聊这句',ui.log)
    expect(ui.inp).to_have_value(original)
    # Rewriting a branch keeps its origin, but a pending send in another
    # conversation takes precedence. Both links must name the room they open.
    ui.inp.fill('')
    ui.leave()
    ui.tap('和太子对话')
    waiting='只留给太子的记录'
    ui.inp.fill(waiting)
    ui.p.route(endpoint,lambda r: r.abort() if r.request.method=='POST' else r.fallback())
    ui.tap('存为本机笔记')
    expect(ui.btn('核对原消息')).to_be_visible(timeout=30000)
    ui.p.unroute(endpoint)
    ui.leave()
    held=ui.p.get_by_role('button',name=re.compile('^核对未确认的消息'))
    expect(held).to_contain_text('太子')
    expect(held).not_to_contain_text('Muse')
    expect(ui.btn('和太子对话')).to_contain_text('送达待核')
    expect(ui.btn('和太子对话')).not_to_contain_text('草稿')
    ui.shot('right-recipient')
    held.click()
    expect(ui.p.locator('.room-title')).to_contain_text('太子')
    expect(ui.inp).to_have_value(waiting)
    expect(ui.btn('存为本机笔记')).to_be_disabled()
    before=ui.row['posts'].count('dialogue')
    ui.inp.press('Enter')
    ui.tap('历史')
    expect(ui.dialog.get_by_role('button',name=re.compile('^核对未确认的消息.*太子'))).to_have_count(1)
    expect(ui.dialog.get_by_role('button',name=re.compile('草稿.*太子'))).to_have_count(0)
    ui.shot('right-history')
    ui.dialog.get_by_role('button',name=re.compile('^核对未确认的消息.*太子')).click()
    expect(ui.inp).to_have_value(waiting)
    ui.tap('核对原消息')
    expect(ui.btn('核对原消息')).to_have_count(0,timeout=30000)
    assert ui.row['posts'].count('dialogue')==before
    expect(ui.inp).to_have_value(waiting)
    expect(ui.btn('存为本机笔记')).to_be_enabled()
    ui.inp.fill('')
    ui.leave()
    resume=ui.p.get_by_role('button',name=re.compile('^继续编辑草稿'))
    expect(resume).to_contain_text('另聊 · Muse')
    resume.click()
    expect(ui.btn('去掉关联')).to_be_visible()
    ui.inp.fill(original)
    ui.row['recipientRecovered']=True
    ui.p.route(endpoint,drop)
    ui.tap('存为本机笔记')
    expect(ui.btn('核对原消息')).to_be_visible(timeout=30000)
    ui.p.unroute(endpoint)
    ui.inp.fill(update)
    ui.tap('核对原消息')
    expect(ui.btn('核对原消息')).not_to_be_visible(timeout=30000)
    expect(ui.inp).to_have_value(update)
    ui.tap('存为本机笔记')
    expect(ui.log).to_contain_text(update,timeout=30000)
    ui.shot('branch-edited')
    ui.tap('新对话')
    ui.tap('发起蜂群研讨',ui.dialog)
    ui.dialog.get_by_role('textbox',name='蜂群目标').fill(seed)
    ui.dialog.get_by_role('textbox',name='蜂群名称').fill('周末集市')
    ui.p.route(endpoint,drop)
    ui.tap('保存计划',ui.dialog)
    expect(ui.btn('核对原研讨')).to_be_enabled(timeout=35000)
    ui.p.unroute(endpoint)
    ui.tap('核对原研讨')
    expect(ui.btn('保存计划')).to_be_enabled(timeout=30000)
    expect(ui.dialog.get_by_role('textbox',name='蜂群目标')).to_have_value(seed)
    ui.shot('plan-unsent')
    ui.tap('保存计划',ui.dialog)
    expect(ui.log).to_contain_text(seed,timeout=30000)
    ui.tap('历史')
    expect(ui.dialog.get_by_text('草稿',exact=False)).to_have_count(0)
    ui.shot('one-plan')
    check()

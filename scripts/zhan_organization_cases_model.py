"""Installed Chromium cases. Run via test_zhan_organization_browser.py."""
import time

from playwright.sync_api import expect


def feedback(ui):
    private = '先在这里记下存量，不交给任何成员。'
    topic = '周末旧书摊'

    if not ui.fresh:
        assert not ui.usage()['model'] and ui.usage()['available']
        after = ui.record_usage('after_restart')
        assert after['used'] == 3 and after['unknown'] == 1 and after['answered'] == 2
        assert ui.api('dialogue/attention')['incidents']==1
        ui.tap('进入群聊 ' + topic)
        expect(ui.log).to_contain_text('旧书摊', timeout=30000)
        expect(ui.log).not_to_contain_text(private)
        ui.tap('脉络')
        ui.shot('cold-stopped')
        ui.p.locator('.org-forward').filter(has_text='我的标记').first.click()
        marks = ui.p.locator('section[aria-label=我的标记]')
        expect(marks.locator('.marked-message')).to_have_count(2, timeout=30000)
        ui.tap('收藏 1', marks)
        expect(marks.locator('.marked-message')).to_have_count(1, timeout=30000)
        expect(marks).to_contain_text('有帮助')
        ui.shot('cold-marks')
        return
    ui.start_chat()
    ui.inp.fill(private)
    ui.tap('连接本机模型，开始对话')
    amount = ui.dialog.get_by_role('spinbutton', name='此次可用次数')
    amount.fill('4')
    ui.tap('启用本机模型')
    expect(ui.btn('停用本机模型')).to_be_visible(timeout=90000)
    ui.tap('返回', ui.dialog)
    expect(ui.btn('存为本机笔记')).to_be_enabled(timeout=25000)
    ui.shot('bound-note')
    ui.inp.press('Enter')
    expect(ui.log).to_contain_text(private, timeout=30000)
    assert ui.usage()['used'] == 0 and ui.usage()['reserved'] == 0
    ui.prepare_group(topic, '礼部', '兵部')
    ui.tap('进入群聊', ui.dialog)
    expect(ui.p.locator('.room-title')).to_contain_text(topic, timeout=30000)
    ui.p.get_by_role('combobox', name='谁来回答').select_option(label='点名多人')
    choices = ui.p.locator('[aria-label=选择回答成员]')
    choices.locator('button').last.click()
    choices.locator('button').first.click()
    first = ui.api('dialogue')['rooms'][0]
    assert first['title'] == topic
    question = '周末旧书摊开张，请各自给一句不超12字的建议。'
    expect(choices.locator('[aria-pressed=true]')).to_have_count(2)
    ui.p.get_by_role('combobox',name='谁来回答').select_option(label='分别回答')
    ui.inp.fill('@礼部 ＠兵部一席 '+question)
    expect(ui.btn('发送')).to_be_disabled()
    ui.tap('请礼部、兵部一席回答',ui.p.get_by_role('group',name='点名回答'))
    expect(ui.inp).to_have_value(question)
    expect(choices.locator('[aria-pressed=true]')).to_have_text(['礼部','兵部一席'])
    ui.shot('named-selection')
    start = time.monotonic()
    ui.tap('发送')
    expect(ui.btn('停止回复')).to_be_visible(timeout=35000)
    assert ui.usage()['remaining'] == 2
    ui.shot('named-running')
    ui.leave()
    ui.tap('BOT')
    queue = ui.p.get_by_role('region',name='成员回复进度')
    pending = queue.locator('.org-forward')
    expect(pending).to_have_count(2,timeout=30000)
    expect(pending.first).to_contain_text('正在回复',timeout=30000)
    expect(pending.first).to_contain_text('礼部')
    expect(pending.last).to_contain_text('兵部一席')
    expect(pending.last).to_contain_text(topic)
    expect(queue).not_to_contain_text('Muse')
    ui.shot('active-members')
    ui.tap('排队 1',queue)
    expect(pending).to_have_count(1)
    expect(pending).to_contain_text('兵部一席')
    ui.tap('回复中 1',queue)
    expect(pending).to_have_count(1)
    expect(pending).to_contain_text('礼部')
    pending.click()
    expect(ui.p.locator('.room-title')).to_contain_text(topic)
    expect(ui.log).to_contain_text(question,timeout=30000)
    assert ui.usage()['remaining']==2
    ui.row['activeLinks']=True
    ui.leave()
    ui.tap('最近')
    if ui.width>=880:
        ui.tap('和Muse对话')
    while True:
        state = ui.usage()
        if state['answered'] == 2 or state['unknown']:
            break
        if time.monotonic() - start > 2280:
            raise TimeoutError('two replies still pending')
        ui.p.wait_for_timeout(5000)
    ui.record_usage('named', state)
    assert state['answered'] == 2 and state['unknown'] == 0
    expect(ui.btn('进入群聊 '+topic)).to_contain_text('2 条未读',timeout=48000)
    unseen=next(r for r in ui.api('dialogue')['rooms'] if r['id']==first['id'])
    assert unseen['unread']==2 and unseen['firstUnread']==1
    ui.shot('unread')
    ui.tap('进入群聊 '+topic)
    expect(ui.btn('停止回复')).not_to_be_visible(timeout=60000)
    expect(ui.log.locator('.room-answer')).to_have_count(2, timeout=30000)
    ui.row['namedMs'] = round((time.monotonic() - start) * 1000)
    transcript = ui.api('dialogue/' + first['id'])['turns']
    assert len(transcript) == 1 and transcript[0]['mode'] == 'named'
    answers = transcript[0]['replies']
    ui.row['answerMs'] = [r['elapsedMs'] for r in answers]
    assert [r['actor'] for r in transcript[0]['replies']] == first['people'][1:]
    ui.shot('named-results')
    expect(ui.log.locator('[data-unread]')).to_have_count(0,timeout=30000)
    assert next(r for r in ui.api('dialogue')['rooms'] if r['id']==first['id'])['unread']==0
    ui.tap('查看礼部资料',ui.log)
    expect(ui.aside).to_contain_text('礼部',timeout=35000)
    ui.shot('from-answer')
    ui.tap('回到对话',ui.aside)
    expect(ui.log.locator('.room-answer')).to_have_count(2)
    one, two = ui.log.locator('.room-answer').all()
    ui.inp.fill('说说你这样建议的理由。')
    one.click()
    ui.tap('追问礼部',ui.log)
    mode=ui.p.get_by_role('combobox',name='谁来回答')
    expect(mode.locator('option:checked')).to_have_text('@礼部')
    expect(ui.btn('取消引用')).to_contain_text(answers[0]['text'])
    expect(ui.inp).to_have_value('说说你这样建议的理由。')
    ui.shot('followup')
    ui.tap('取消引用')
    expect(mode.locator('option:checked')).to_have_text('点名多人')
    assert ui.usage()['used']==2
    ui.inp.fill('')
    one.click()
    ui.tap('有帮助', ui.log)
    expect(ui.log).to_contain_text('有帮助', timeout=30000)
    expect(ui.log.locator('.message-mark')).to_have_count(1)
    one.click()
    ui.tap('收藏', ui.log)
    expect(ui.log).to_contain_text('已收藏 · 有帮助', timeout=25000)
    two.click()
    ui.tap('待核实', ui.log)
    expect(ui.log.locator('.message-mark')).to_have_count(2)
    assert ui.usage()['used'] == 2
    ui.shot('feedback')
    ui.tap('脉络')
    ui.p.locator('.org-forward').filter(has_text='活动与用量').first.click()
    activity = ui.p.locator('.room-activity')
    ui.tap('成员贡献',activity)
    rows=activity.locator('.ra-member')
    expect(rows).to_have_count(2,timeout=30000)
    expect(rows.filter(has_text='礼部')).to_contain_text('有帮助 1')
    expect(rows.filter(has_text='兵部一席')).to_contain_text('待核实 1')
    expect(rows.filter(has_text='Muse')).to_have_count(0)
    expect(rows.first).to_contain_text('词元')
    expect(activity).not_to_contain_text(private)
    ui.shot('contributions')
    rows.filter(has_text='礼部').click()
    expect(activity.locator('.ra-row')).to_have_count(1,timeout=30000)
    ui.tap('返回成员贡献',activity)
    expect(rows).to_have_count(2,timeout=30000)
    rows.filter(has_text='兵部一席').click()
    activity.locator('.ra-row').click()
    ui.tap('回到消息',activity)
    expect(ui.log.locator('.room-turn.located')).to_contain_text(question,timeout=30000)
    ui.tap('回到最新')
    assert ui.usage()['used']==2
    ui.tap('脉络')
    ui.p.locator('.org-forward').filter(has_text='我的标记').first.click()
    marks = ui.p.locator('section[aria-label=我的标记]')
    expect(marks.locator('.marked-message')).to_have_count(2, timeout=30000)
    ui.shot('feedback-list')
    ui.tap('待核实 1', marks)
    expect(marks.locator('.marked-message')).to_have_count(1, timeout=22000)
    expect(marks).to_contain_text(answers[1]['text'])
    marks.locator('.marked-message').click()
    expect(ui.log.locator('.room-turn.located')).to_be_visible(timeout=22000)
    ui.tap('回到最新')
    expect(ui.log.locator('.room-answer')).to_have_count(2, timeout=30000)
    assert ui.usage()['used'] == 2
    ui.inp.fill('再从各自职责出发，展开说说旧书摊的注意事项。')
    ui.tap('发送')
    expect(ui.btn('停止回复')).to_be_enabled(timeout=50000)
    deadline = time.monotonic() + 50
    while ui.usage()['running'] != 1:
        assert time.monotonic() < deadline
        ui.p.wait_for_timeout(500)
    assert ui.usage()['reserved'] == 1
    expect(ui.p.locator('.room-routing')).to_contain_text('余 0 次')
    expect(ui.p.locator('.room-foot')).not_to_contain_text('用完')
    expect(ui.p.locator('.room-foot')).not_to_contain_text('次数不足')
    ui.p.wait_for_timeout(3200)
    ui.tap('停止回复')
    expect(ui.btn('停止回复')).not_to_be_visible(timeout=45000)
    last = ui.api('dialogue')['rooms'][0]
    ui.row['stopStates'] = [job['state'] for job in last['jobs']]
    assert ui.row['stopStates'] == ['unknown', 'cancelled']
    stopped = ui.record_usage('stopped')
    assert stopped['used'] == 3 and stopped['unknown'] == 1
    assert stopped['remaining'] == 1 and stopped['reserved'] == 0
    ui.shot('stopped')
    # Bringing back a private reminder must never preselect the previous
    # recipients, even with a model still connected and one call available.
    expect(mode.locator('option:checked')).to_have_text('点名多人')
    ui.p.locator('.room-title').click()
    ui.tap('待办',ui.dialog.locator('.rb-tabs'))
    ui.tap('＋ 添加待办',ui.dialog)
    reminder='我自己清点旧书。'
    ui.dialog.get_by_role('textbox',name='待办内容').fill(reminder)
    ui.tap('保存待办',ui.dialog)
    ui.tap('带入草稿',ui.dialog)
    expect(ui.inp).to_have_value(reminder)
    expect(mode.locator('option:checked')).not_to_have_text('点名多人')
    expect(ui.btn('存为本机笔记')).to_be_enabled()
    expect(ui.btn('发送')).to_have_count(0)
    assert ui.usage()['remaining']==1
    ui.shot('private-todo')
    ui.inp.fill('')
    ui.tap('对话工具')
    ui.tap('模型与用量')
    ui.tap('停用本机模型', ui.dialog)
    expect(ui.btn('启用本机模型')).to_be_visible(timeout=45000)
    assert not ui.usage()['model']
    ui.shot('disabled')
    ui.tap("返回",ui.dialog)
    ui.leave()
    # Filter a complete round without counting other members as delivered.
    def find(label):
        ui.tap("菜单与对话")
        ui.p.get_by_label("搜索工作台").fill(label)
        ui.p.locator(".drawer-results").get_by_text(label,exact=True).first.click()
    find("任务队列")
    tasks=ui.p.get_by_role("region",name="本机回复任务")
    expect(tasks).to_contain_text("共 4 次分工",timeout=35000)
    expect(tasks).to_contain_text("1 条结果待核，1 条已取消")
    tasks.get_by_label("按话题查看分工").select_option(label=topic)
    tasks.get_by_label("按回复状态筛选").select_option("unknown")
    expect(tasks.locator(".pj-round")).to_have_count(1,timeout=30000)
    expect(tasks.locator(".pj-round")).to_contain_text("已取消")
    expect(tasks).not_to_contain_text(private)
    ui.shot("interrupted-round")
    find("全部想法与裁决")
    groups=ui.p.get_by_role("region",name="待我定分类")
    expect(groups).to_contain_text("中断回复 2",timeout=40000)
    ui.tap("中断回复 2",groups)
    area=ui.p.get_by_role("region",name="回复中断记录")
    line=area.locator(".ri-line").filter(has_text="已停止")
    expect(line).to_have_count(1,timeout=22000)
    line.locator(":scope > summary").click()
    line.locator("select").select_option("stopped")
    ui.tap("全部 2",groups)
    ui.tap("中断回复 2",groups)
    expect(line.locator("select")).to_have_value("stopped")
    ui.shot("pending-interruptions")
    ui.tap("确认并移入历史",line)
    expect(groups).to_contain_text("中断回复 1",timeout=40000)
    expect(area).to_contain_text("已知停止",timeout=20000)
    expect(area.locator(".ri-line")).to_have_count(1)
    expect(area.locator(".ri-line")).to_contain_text("结果未知")
    assert ui.api("dialogue/attention")["incidents"]==1
    assert ui.usage()["used"]==3 and ui.usage()["reserved"]==0
    ui.shot("one-remains")
    ui.row.update(ownerChoices=1,unknownStillPending=True)


def journey(ui):

    def prompt(message, mark):
        ui.inp.fill(message)
        ui.tap('发送')
        expect(ui.log).to_contain_text(message, timeout=35000)
        expect(ui.inp).to_have_value('')
        ui.shot(mark + '-running')

    def wait_for(needed, mark):
        start = time.monotonic()
        while True:
            rows = ui.api('dialogue')
            stat = rows['usage']
            if stat['answered'] >= needed or stat['unknown']:
                break
            if time.monotonic() - start > 3300:
                raise TimeoutError('inference not confirmed')
            ui.p.wait_for_timeout(6000)
        assert stat['unknown'] == 0 and stat['answered'] >= needed, stat
        expect(ui.btn('停止回复')).not_to_be_visible(timeout=60000)
        expect(ui.log.locator('.room-answer').first).to_be_visible(timeout=50000)
        ui.shot(mark)
        turns = ui.api('dialogue/' + rows['rooms'][0]['id'])['turns']
        replies = turns[-1]['replies']
        assert len(replies) == (3 if mark == 'swarm' else 1)
        assert all(r['state'] == 'answered' and r['text'].strip() for r in replies)
        assert stat['answered'] == needed
        if mark == 'swarm':
            assert replies[-1]['actor'] == rows['rooms'][0]['lead']
            assert replies[-1]['contextMeter']['required']==2
            assert [r['contextMeter']['included'] for r in replies]==[0,0,2]
            if 'totals' in replies[-1]:
                report = replies[-1]['totals']
                assert report['scope']=='final'
                expect(ui.log).to_contain_text('最终方案复算')
                ui.row['allocationCheck'] = report
                if report.get('proposal'):
                    assert report['attention'] is True
                    proposal = ui.log.locator('.room-proposal').last
                    expect(proposal).to_have_text('可选调整　'+report['proposal'])
                    proposal.scroll_into_view_if_needed()
                    ui.shot('allocation')
            assert all('场地费100元' not in r['text'] or r.get('conflicts') or '无需场地费' in r['text']
                       for r in replies)
            assert len({r['assignment'] for r in replies}) == 3
        if mark=='followed':
            assert turns[-1]['mode']=='ask' and len(turns)==2
            assert replies[0]['contextMeter']['required']==1
            quoted=turns[-1]['quote']
            source=turns[0]['replies'][0]
            assert quoted['turn']==turns[0]['id'] and quoted['text']==source['text']
            assert quoted['actor']==source['actor']==replies[0]['actor']
            expect(ui.log.locator('blockquote')).to_contain_text(source['text'])
        ui.record_usage(mark, stat)
        ui.row[mark].update(elapsed=round(time.monotonic()-start, 2),
                            answerMs=[r['elapsedMs'] for r in replies],
                            replies=[{k:r[k] for k in ('name','text','model','assignment','overLength','totals','conflicts','contextMeter','prompt','completion') if k in r}
                                     for r in replies])

    expect(ui.btn('和Muse对话')).to_be_visible()
    before = ui.usage()
    assert before['available'] and (not before['model']) and (before['threads'] == 1)
    ui.shot('home')
    ui.tap('和Muse对话')
    ui.tap('连接本机模型，开始对话')
    amount = ui.dialog.get_by_role('spinbutton', name='此次可用次数')
    amount.fill('0')
    expect(ui.btn('启用本机模型')).to_be_disabled()
    amount.fill('6')
    ui.dialog.locator('summary').filter(has_text='处理器').click()
    ui.dialog.get_by_role('combobox',name='本机推理线程').select_option(str(ui.threads))
    ui.shot('connect')
    ui.tap('启用本机模型')
    expect(ui.btn('停用本机模型')).to_be_visible(timeout=90000)
    assert ui.usage()['remaining'] == 6
    assert ui.usage()['threads'] == ui.threads
    ui.tap('返回', ui.dialog)
    expect(ui.inp).to_be_in_viewport()
    prompt('我想周六在小区办一场旧书交换会，第一次办。最先该做哪两件事？请用两句话说。', 'muse')
    wait_for(1, 'single')
    ui.tap('脉络')
    ui.shot('single-trace')
    ui.tap('对话')
    ui.leave()
    ui.tap('蜂群')
    ui.tap('发起蜂群研讨')
    ui.dialog.get_by_role('textbox', name='蜂群目标').fill('小区旧书交换会有40人，场地免费。物料预算300元，怎么安排？请给出分项金额，留出机动金，100字以内。')
    ui.dialog.get_by_role('textbox', name='蜂群名称').fill('社区旧书交换会')
    ui.shot('crew-assignment')
    ui.tap('开始研讨', ui.dialog)
    expect(ui.log).to_contain_text('物料预算', timeout=45000)
    expect(ui.p.locator('.room-routing')).to_contain_text('余 2 次')
    expect(ui.p.locator('.room-foot')).not_to_contain_text('次数不足')
    expect(ui.p.locator('.room-foot')).not_to_contain_text('次数不够')
    ui.shot('crew-sent')
    ui.leave()
    ui.shot('crews')
    ui.tap('BOT')
    queue = ui.p.get_by_role('region',name='成员回复进度')
    expect(queue.locator('.org-swarm-mark')).to_have_count(3,timeout=30000)
    expect(queue).to_contain_text('社区旧书交换会')
    ui.shot('active-swarm')
    ui.tap('蜂群')
    ui.tap('查看蜂群 社区旧书交换会')
    wait_for(4, 'swarm')
    ui.tap('脉络')
    trace = ui.p.locator('.room-trace li details').last
    trace.locator('summary').click()
    expect(trace).to_contain_text('本次上下文占用')
    expect(trace).to_contain_text('同轮意见 2 条')
    trace.locator('.context-usage').scroll_into_view_if_needed()
    ui.shot('swarm-trace')
    ui.tap('对话')
    suspected=[r for r in ui.row["swarm"]["replies"] if
        r.get("conflicts") or r.get("totals",{}).get("attention") or r.get("overLength")]
    if suspected:
        ui.tap("脉络")
        ui.p.locator(".room-trace .org-forward").filter(has_text="选择与经验").first.click()
        area=ui.p.get_by_role("region",name="本话题的成员经验")
        ui.tap("本话题的成员经验",area)
        flags=area.locator(".ml-row").filter(has_text="自动发现差异")
        expect(flags).to_have_count(len(suspected),timeout=20000)
        ui.shot("discovered")
        flags.first.click()
        expect(area).to_contain_text("暂不能使用")
        expect(area).to_contain_text("自动发现差异")
        expect(area.locator(".ml-issue").first).to_be_visible()
        assert not ui.btn("仅本次使用",area).count() and not ui.btn("我已核实并保存",area).count()
        ui.shot("objection")
        reason="这次回复有未核对的差异，先不要作为以后办理的依据。"
        area.get_by_label("记录原因").fill(reason)
        ui.tap("否决候选",area)
        expect(area).to_contain_text("已否决",timeout=20000)
        expect(area).to_contain_text(reason)
        assert ui.usage()["used"]==4 and ui.usage()["remaining"]==2
        ui.shot("withheld")
        ui.row.update(flagged=len(suspected),rejected=1,extraCallsForObservation=0)
        ui.tap("返回",ui.p.get_by_role("region",name="选择与经验",exact=True))
        ui.tap("对话")
    ui.prepare_group('活动宣传', '礼部')
    ui.shot('group-assignment')
    ui.tap('进入群聊', ui.dialog)
    content='请替小区旧书交换会写一句温暖的招募语，不超过30字。'
    ui.inp.fill('@礼 '+content)
    expect(ui.btn('发送')).to_be_disabled()
    ui.tap('礼部',ui.p.get_by_role('group',name='点名回答'))
    expect(ui.inp).to_have_value(content)
    expect(ui.p.get_by_role('combobox',name='谁来回答').locator('option:checked')).to_have_text('@礼部')
    prompt(content, 'group')
    wait_for(5, 'named')
    assert ui.usage()['remaining']==1
    ui.p.get_by_role('combobox',name='谁来回答').select_option(label='分别回答')
    ui.inp.fill('请各自再说一句。')
    expect(ui.p.locator('.room-foot')).to_contain_text('次数不够')
    expect(ui.btn('发送')).to_be_disabled()
    ui.log.locator('.room-answer').first.click()
    ui.tap('追问礼部',ui.log)
    expect(ui.p.get_by_role('combobox',name='谁来回答').locator('option:checked')).to_have_text('@礼部')
    expect(ui.btn('取消引用')).to_contain_text('礼部')
    endpoint = ui.origin + '/api/stage-e/dialogue'
    locked = []
    def inspect_follow(route):
        if route.request.method == 'POST':
            expect(ui.btn('取消引用')).to_be_disabled()
            expect(ui.p.get_by_role('combobox',name='谁来回答')).to_be_disabled()
            body = route.request.post_data_json
            assert body['mode'] == 'ask' and body['to'] == body['quote']['actor']
            locked.append(True)
        route.fallback()
    ui.p.route(endpoint, inspect_follow)
    prompt('请改成一句不超过16字的招募语，要提到旧书。','follow')
    ui.p.unroute(endpoint, inspect_follow)
    assert locked == [True]
    ui.row['lockedFollow'] = True
    wait_for(6,'followed')
    expect(ui.p.get_by_role('combobox',name='谁来回答').locator('option:checked')).to_have_text('分别回答')
    assert ui.usage()['remaining'] == 0
    ui.inp.fill('新问题')
    expect(ui.p.locator('.room-foot')).to_contain_text('次数已用完')
    expect(ui.btn('发送')).to_be_disabled()
    ui.inp.fill('')
    ui.tap('历史')
    expect(ui.dialog.locator('.org-swarm-mark')).to_have_count(1)
    ui.shot('history')
    assert len(ui.api('dialogue')['rooms']) == 3

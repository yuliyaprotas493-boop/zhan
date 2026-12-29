"""Installed Chromium cases. Run via test_zhan_organization_browser.py."""
import base64
import hashlib
import json
from pathlib import Path
import re
import tempfile

from playwright.sync_api import expect


PIXELS = """async s=>{
          const i=await createImageBitmap(new Blob([Uint8Array.from(atob(s),c=>c.charCodeAt(0))],{type:'image/png'}));
          const c=document.createElement('canvas'); c.width=i.width;c.height=i.height;
          const x=c.getContext('2d');x.drawImage(i,0,0);i.close();
          const px=n=>[...x.getImageData(Math.floor(c.width*n),Math.floor(c.height*n),1,1).data];
          return {size:[c.width,c.height],mid:px(.5),outside:px(.06)}
        }"""


def contacts(ui):
    area = ui.p.locator('.room-activity')
    identity = ui.aside.get_by_role('region', name='成员档案')
    image = ui.p.locator('.room-image')
    device = ui.p.locator('.room-device')
    annotation = '这次会议只比较两条路线，不允许采购。'
    suffix = '-' + str(ui.width)

    def pixels(data):
        return ui.p.evaluate(PIXELS, base64.b64encode(data).decode())

    def mask():
        canvas = image.locator('canvas')
        expect(canvas).to_be_visible(timeout=30000)
        ui.p.wait_for_timeout(420)
        b = canvas.bounding_box()
        assert b and b['width'] > 40 and (b['height'] > 40)
        coords = [(b['x'] + b['width'] * f, b['y'] + b['height'] * f) for f in (0.27, 0.33, 0.45, 0.56, 0.68, 0.73)]
        if ui.width < 880:
            cdp = ui.ctx.new_cdp_session(ui.p)
            for index, (x, y) in enumerate(coords):
                cdp.send('Input.dispatchTouchEvent', {
                    'type': 'touchStart' if not index else 'touchMove',
                    'touchPoints': [{'x': x, 'y': y, 'id': 0}],
                })
                ui.p.wait_for_timeout(48)
            cdp.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
            ui.p.wait_for_timeout(650)
            cdp.detach()
        else:
            ui.p.mouse.move(*coords[0])
            ui.p.mouse.down()
            ui.p.mouse.move(*coords[-1], steps=6)
            ui.p.mouse.up()
        expect(ui.btn('下载 PNG', image)).to_be_enabled(timeout=10000)
    members = ui.api('directory')
    assert len(members['bots']) == 14 and len(members['seats']) == 7
    initial_roster = json.dumps(members, ensure_ascii=False, sort_keys=True)
    ui.tap('BOT')
    expect(ui.p.locator('.org-home .org-contact')).to_have_count(14)
    ui.shot('contacts' + suffix)
    ui.tap('查看常驻职能 7 席')
    expect(ui.p.locator('.org-home .org-contact')).to_have_count(7)
    ui.shot('functions' + suffix)
    source = ui.dest / ('functions' + suffix + '.png')
    raw = source.read_bytes()
    initial = pixels(raw)
    assert initial['mid'] != [0, 0, 0, 255]
    if ui.fresh:
        for i, seat in enumerate(members['seats']):
            ui.tap('咨询' + seat['founderName'])
            expect(ui.p.locator('.room-title')).to_contain_text(seat['founderName'])
            expect(ui.btn('查成员职责')).to_be_in_viewport(ratio=0.95, timeout=12000)
            with ui.p.expect_response(
                lambda r: r.url.endswith('/api/stage-e/dialogue') and r.request.method == 'POST',
                timeout=22000,
            ) as lookup:
                ui.tap('查成员职责')
            assert lookup.value.ok and lookup.value.request.post_data_json['people'] == [seat['founder']]
            expect(ui.log.locator('.room-record')).to_contain_text(seat['purpose'], timeout=30000)
            if i == 1:
                ui.inp.fill(annotation)
                ui.tap('存为本机笔记')
                expect(ui.log).to_contain_text(annotation, timeout=30000)
                ui.shot('founder-chat')
            else:
                expect(ui.log).not_to_contain_text(annotation)
            ui.leave()
            if ui.width < 880:
                expect(ui.btn('咨询' + seat['founderName'])).to_be_visible()
    ui.row['consultations'] = len(ui.api('dialogue')['rooms'])
    assert ui.row['consultations'] == 7
    ui.tap('总架构师的档案')
    expect(identity).to_contain_text('确定技术方向', timeout=30000)
    ui.tap('近七天用量', identity)
    expect(identity).to_contain_text('近七天没有分配', timeout=30000)
    ui.shot('identity' + suffix)
    ui.tap('查看回复记录', identity)
    expect(area.get_by_label('筛选成员')).to_have_value(members['seats'][1]['founder'])
    ui.tap('返回', area)
    ui.tap('对话')
    ui.leave()
    ui.menu('设备与存储')
    time = device.locator('.rd-time')
    expect(time).to_be_visible(timeout=30000)
    with ui.p.expect_response('**/api/stage-e/dialogue/device') as r:
        ui.tap('刷新', device)
    snapshot = r.value.json()
    assert r.value.ok and (not snapshot['actionAllowed']) and (snapshot['space']['journal'] > 0)
    assert '/tmp' not in json.dumps(snapshot) and '/workspace' not in json.dumps(snapshot)
    assert set(snapshot['group']) == {'affinity', 'cpu', 'memory', 'current'}
    ui.row['deviceFields'] = sorted(snapshot['group'])
    expect(time).to_be_visible(timeout=30000)
    ui.shot('device' + suffix)
    ui.tap('返回', device)
    ui.tap('对话')
    ui.tap('对话工具')
    ui.tap('截图涂黑')
    count = len(ui.row['posts'])
    image.get_by_label('选择图片').set_input_files(source)
    expect(image.locator('canvas')).to_be_visible(timeout=30000)
    expect(ui.btn('下载 PNG', image)).to_be_disabled()
    ui.tap('放大', image)
    ui.tap('适应窗口', image)
    mask()
    ui.tap('撤销涂黑', image)
    expect(ui.btn('下载 PNG', image)).to_be_disabled()
    mask()
    ui.shot('redaction' + suffix)
    with ui.p.expect_download() as file:
        ui.tap('下载 PNG', image)
    copy = file.value.path().read_bytes()
    observed = pixels(copy)
    assert observed['size'] == initial['size'] and observed['mid'] == [0, 0, 0, 255]
    assert observed['outside'] == initial['outside']
    assert source.read_bytes() == raw and len(ui.row['posts']) == count
    assert b'EXIF' not in copy and b'eXIf' not in copy
    ui.row['redaction'] = dict(original=hashlib.sha256(raw).hexdigest(), exported=hashlib.sha256(copy).hexdigest(),
                               size=observed['size'], center=observed['mid'], outsideUnchanged=True,
                               posts=len(ui.row['posts']) - count)
    ui.tap('返回', image)
    assert initial_roster == json.dumps(ui.api('directory'), ensure_ascii=False, sort_keys=True)


def writing(ui):
    templates = ui.p.locator('section.room-templates')
    diff = ui.p.locator('.material-compare')
    editor = ui.p.get_by_role('textbox', name='创作文稿')

    def options(tool):
        ui.tap('对话工具')
        ui.tap(tool)

    def document(name, days, phone):
        content = f'售后服务\n在门店办理\n签收后 {days} 天内可申请退货\n请携带购物凭证\n工作日受理\n{phone}\n感谢支持'
        return dict(name=name, mimeType='text/plain', buffer=content.encode())

    def view():
        ui.tap('顾客答复', templates)
        ui.tap('预览', templates)
    ui.start_chat()
    if not ui.fresh:
        ui.p.emulate_media(color_scheme='dark')
        options('任务模板')
        templates.get_by_role('searchbox').fill('顾客')
        view()
        expect(templates).to_contain_text('对顾客的影响')
        ui.shot('template-reopen')
        ui.tap('返回', templates)
        ui.tap('返回', templates)
        expect(editor).to_have_value('')
        ui.tap('对话')
        expect(ui.inp).to_have_value('')
        assert len(ui.api('dialogue/templates')['templates']) == 1
        return
    ui.inp.fill('请对照 {{主题}} 的不同口径，列出出处。')
    ui.tap('存为本机笔记')
    ui.tap('请对照 {{主题}} 的不同口径，列出出处。', ui.log)
    ui.tap('存为模板', ui.log)
    expect(templates.get_by_label('模板正文')).to_have_value('请对照 {{主题}} 的不同口径，列出出处。')
    templates.get_by_label('模板标题').fill('顾客答复')
    ui.tap('保存模板', templates)
    field = templates.get_by_role('textbox', name='模板参数 主题')
    expect(field).to_be_visible(timeout=30000)
    ui.tap('编辑', templates)
    templates.get_by_label('模板正文').fill('请对照 {{主题}} 的不同口径，列出出处和对顾客的影响。')
    ui.tap('保存模板', templates)
    expect(field).to_be_visible(timeout=30000)
    ui.tap('归档', templates)
    expect(templates).to_contain_text('已归档', timeout=30000)
    view()
    ui.tap('找回', templates)
    expect(templates).to_contain_text('已找回', timeout=30000)
    view()
    expect(ui.btn('填入草稿', templates)).to_be_disabled()
    field.fill('退货期限')
    ui.shot('template')
    ui.tap('填入草稿', templates)
    expect(ui.inp).to_have_value('请对照 退货期限 的不同口径，列出出处和对顾客的影响。', timeout=30000)
    ui.shot('template-insert')
    options('任务模板')
    view()
    field.fill('调换商品')
    ui.tap('填入草稿', templates)
    expect(templates.get_by_role('alert')).to_contain_text('原文已保留', timeout=30000)
    ui.tap('返回', templates)
    ui.tap('返回', templates)
    ui.tap('对话')
    expect(ui.inp).to_have_value('请对照 退货期限 的不同口径，列出出处和对顾客的影响。')
    ui.inp.fill('')
    options('材料对照')
    files = [document('柜台说明.txt', 7, '现场咨询'), document('网店政策.md', 15, '在线客服'), document('渠道公告.txt', 30, '线上与现场咨询')]
    choose = diff.locator('input[type=file]')
    choose.set_input_files([*files[:1], dict(name='错误编码.txt', mimeType='text/plain', buffer=b'\xff\xfe\xaa\xbb')])
    expect(diff.get_by_role('alert')).to_be_visible()
    choose.set_input_files(files)
    expect(diff.locator('.mc-passage').first).to_be_visible()
    expect(diff).to_contain_text('15 天')
    diff.get_by_role('checkbox').first.check()
    diff.locator('.mc-passage').first.click()
    ui.shot('compare')
    destsel = diff.get_by_label('对照材料')
    destsel.select_option(index=destsel.locator('option').count() - 1)
    expect(diff).to_contain_text('30 天')
    diff.get_by_role('checkbox').first.check()
    ui.shot('compare-more')
    with ui.p.expect_download() as download:
        ui.tap('下载对照', diff)
    plain = download.value.path().read_text()
    assert all((s in plain for s in ('7 天', '15 天', '30 天', '柜台说明', '网店政策', '渠道公告')))
    ui.row['reportBytes'] = len(plain.encode())
    diff.get_by_role('button', name='带回草稿').click()
    expect(ui.inp).to_have_value(re.compile('30 天'))
    assert all((s in ui.inp.input_value() for s in ('7 天', '15 天', '30 天', '柜台说明', '网店政策', '渠道公告')))
    ui.shot('compare-insert')
    request='把这几份售后资料对一下，找出说法不一致的地方，先别改原件。'
    ui.inp.fill(request)
    ui.shot('compare-offered')
    ui.tap('选文件对照')
    choose.set_input_files(files)
    key=diff.get_by_label('查找差异')
    key.fill('退货')
    expect(diff.get_by_role('checkbox')).to_have_count(1)
    diff.get_by_role('checkbox').first.check()
    diff.locator('.mc-passage').first.click()
    ui.shot('literal-lookup')
    key.fill('没有这一条')
    expect(diff).to_contain_text('没有找到关键词')
    destsel.select_option(index=destsel.locator('option').count()-1)
    key.fill('退货')
    diff.get_by_role('checkbox').first.check()
    ui.shot('append')
    diff.get_by_role('button',name='追加到草稿').click()
    expect(ui.inp).to_have_value(re.compile('30 天'))
    selected=ui.inp.input_value()
    assert selected.startswith(request+'\n\n材料对照') and all(s in selected for s in ('7 天','15 天','30 天'))
    assert all(s not in selected for s in ('现场咨询','在线客服'))
    ui.shot('intact-question')
    ui.tap('展开编辑')
    expect(ui.inp).to_have_value(selected)
    expect(ui.log).to_be_hidden()
    ui.shot('full-question')
    ui.tap('新对话')
    ui.tap('新话题 户部',ui.dialog)
    expect(ui.p.locator('.room-title')).to_contain_text('户部')
    expect(ui.inp).to_have_value('')
    ui.leave()
    ui.tap('和Muse对话')
    expect(ui.btn('收起编辑')).to_be_visible()
    expect(ui.inp).to_have_value(selected)
    ui.inp.press('Control+End')
    ui.inp.press('Enter')
    expect(ui.inp).to_have_value(selected+'\n')
    ui.inp.press('Escape')
    expect(ui.log).to_be_visible()
    expect(ui.inp).to_have_value(selected+'\n')
    assert not ui.usage()['used']
    wish='召集几位成员一起讨论下一步，核对费用和宣传文案。'
    ui.inp.fill(wish)
    ui.tap('按这句话组队')
    expect(ui.dialog.get_by_role('textbox',name='蜂群目标')).to_have_value(wish)
    expect(ui.dialog.locator('.org-picks')).to_contain_text('户部')
    expect(ui.dialog.locator('.org-picks')).to_contain_text('礼部')
    ui.shot('from-wish')
    ui.tap('清空',ui.dialog)
    ui.tap('返回',ui.dialog)
    ui.inp.fill('')
    ui.tap('创作')
    ui.p.locator('input[aria-label="导入文本"]').set_input_files(files[0])
    expect(editor).to_have_value(files[0]['buffer'].decode())
    editor.select_text()
    with ui.p.expect_download() as text:
        ui.tap('下载')
    assert text.value.path().read_bytes() == files[0]['buffer']
    editor.fill('')
    ui.tap('对话')
    ui.row['templateCount'] = len(ui.api('dialogue/templates')['templates'])
    assert len(ui.api('dialogue')['rooms']) == 1 and ui.row['templateCount'] == 1
    assert ui.row['posts'].count('dialogue') == 1 and ui.row['posts'].count('dialogue/templates') == 4


def files(ui):
    files = ui.p.locator('section[aria-label=本机文件]')
    preview = ui.p.locator('section[aria-label=文件预览]')
    paper = ui.p.get_by_role('textbox', name='创作文稿')
    diff = ui.p.locator('.material-compare')
    trace = ui.p.locator('section[aria-label=选择与经验]')
    notes = '交换会的场地怎么选？'
    park = '在小区公园办'
    hall = '用社区会议室'
    reason = '天气不稳，室内合适'
    obs = '有40人到场，换出62本书'
    editor = ui.p.locator('.wish-editor')
    group = '社区活动筹备'
    name = '读书分享'
    original_group_note = '从图书室调两张桌子'

    def choose(label, text):
        ui.tap(label)
        editor.locator('textarea').fill(text)

    def learning():
        ui.menu('选择与经验')
        trace.get_by_role('searchbox', name='搜索想法和选择').fill('会议室')
        trace.locator('.rl-row').filter(has_text=notes).first.click()
        ui.tap('查看记录', trace)
        expect(trace).to_contain_text(obs, timeout=30000)
        expect(trace).to_contain_text(hall)
        ui.shot('experience-' + str(ui.width))
        trial = trace.get_by_role('searchbox', name='查找选择和经验')
        trial.fill('到场')
        expect(trace).to_contain_text(obs)
        expect(trace).not_to_contain_text(reason)
        ui.tap('回到原想法', trace)
        expect(ui.p.locator('.discussion')).to_contain_text(notes, timeout=30000)
        ui.tap('返回', ui.dialog)
    if not ui.fresh:
        ui.p.emulate_media(color_scheme='dark')
        state = ui.api('dialogue')
        assert len(state['rooms']) == 2 and (not state['usage']['used'])
        ui.tap('进入群聊 ' + group)
        expect(ui.log).to_contain_text(original_group_note, timeout=30000)
        ui.tap('进入群聊 ' + name)
        expect(ui.p.locator('.room-title')).to_contain_text(name)
        expect(ui.log).not_to_contain_text(original_group_note)
        ui.shot('groups-restored')
        learning()
        return
    ui.menu('本机文件')
    with tempfile.TemporaryDirectory() as z:
        folder = Path(z) / '活动资料'
        (folder / '各组公告').mkdir(parents=True)
        texts = {
            '须知.txt': '活动须知\n每人限带5本书\n活动结束请带走余书',
            '各组公告/旧版.md': '活动须知\n每人限带8本书\n活动结束请带走余书',
            '资料.csv': '时间,活动\n14点,开始',
            '.旧记录.txt': '已作废',
            '不能选择.bin': '未识别',
        }
        for path, val in texts.items():
            (folder / path).write_text(val)

        def upload():
            files.get_by_label('选择目录').set_input_files(folder)
            expect(files).to_contain_text('3 份文本', timeout=24000)
        upload()
        ui.shot('directory')
        files.locator('.rf-folder').first.click()
        expect(files).to_contain_text('旧版.md')
        ui.tap('上一级', files)
        field = files.get_by_role('searchbox', name='搜索文件名')
        field.fill('每人限带')
        ui.tap('搜正文', files)
        expect(files.locator('.rf-file')).to_have_count(2)
        ui.shot('files-search')
        files.locator('.rf-file button').filter(has_text='须知').click()
        preview.get_by_label('选择第 2 行').check()
        ui.shot('file-preview')
        ui.tap('加入文稿', preview)
        expect(paper).to_have_value(re.compile('每人限带5本书'))
        ui.tap('本机文件', ui.p.locator('.room-paper'))
        upload()
        field.fill('每人限带')
        ui.tap('搜正文', files)
        expect(files.locator('.rf-file')).to_have_count(2)
        for box in files.locator('.rf-file input').all():
            box.check()
        ui.tap('材料对照（2）', files)
        expect(diff.locator('.mc-passage').first).to_be_visible(timeout=25000)
        expect(diff).to_contain_text('限带8本书')
        expect(diff).to_contain_text('限带5本书')
        ui.shot('directory-diff')
        ui.tap('返回', diff)
        paper.fill('')
        ui.tap('本机文件', ui.p.locator('.room-paper'))
        upload()
        files.locator('.rf-file button').filter(has_text='须知').click()
        preview.get_by_label('选择第 2 行').check()
        ui.tap('带回草稿', preview)
        expect(ui.inp).to_have_value(re.compile('每人限带5本书'))
        assert not ui.api('dialogue')['rooms'] and (not ui.row['posts'].count('dialogue'))
        ui.inp.fill('')
        assert {n: (folder / n).read_text() for n in texts} == texts
    ui.prepare_group(group, '礼部')
    ui.tap('进入群聊', ui.dialog)
    expect(ui.p.locator('.room-title')).to_contain_text(group, timeout=30000)
    assert len(ui.api('dialogue')['rooms']) == 1 and (not ui.usage()['used'])
    ui.inp.fill(original_group_note)
    ui.tap('存为本机笔记')
    expect(ui.log).to_contain_text(original_group_note, timeout=24000)
    ui.p.locator('.room-title').click()
    ui.tap('调整成员，另开群聊，不带入原消息', ui.dialog)
    ui.dialog.get_by_role('textbox', name='群聊名称').fill(name)
    ui.dialog.get_by_role('button', name='户部').first.click()
    ui.shot('regroup')
    ui.tap('进入群聊', ui.dialog)
    expect(ui.p.locator('.room-title')).to_contain_text(name, timeout=30000)
    expect(ui.log).not_to_contain_text(original_group_note)
    assert len(ui.api('dialogue')['rooms']) == 2 and (not ui.usage()['used'])
    ui.leave()
    ui.tap('记一件事')
    ui.p.locator('.wish-form textarea').fill(notes)
    ui.tap('仅讨论')
    for choice in (park, hall):
        choose('添加做法', choice)
        ui.tap('加入比较')
        expect(editor).to_be_hidden(timeout=30000)
    ui.p.locator('.wish-candidate').filter(has_text=hall).get_by_role('button', name='考虑这个').click()
    editor.locator('textarea').fill(reason)
    ui.tap('记下这次选择')
    expect(editor).to_be_hidden(timeout=30000)
    choose('记录实际结果', obs)
    ui.tap('保存结果')
    expect(editor).to_be_hidden(timeout=30000)
    ui.tap('返回', ui.dialog)
    learning()
    assert not ui.api('workspaces')['workspaces']

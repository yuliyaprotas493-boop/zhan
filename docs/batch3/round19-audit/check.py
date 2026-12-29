"""Run with unoptimized Python, Chromium and Playwright. No HTTP transport."""
from pathlib import Path
from playwright.sync_api import sync_playwright, Error
from decimal import Decimal
import json, re, sys, hashlib, io, zipfile

src = Path(sys.argv[1]).resolve()
raw = src.read_bytes()
assert __debug__ and hashlib.sha256(raw).hexdigest() == sys.argv[2]
print(src.name, sys.argv[2])
url = 'https://offline.invalid/'
errors = []
requests = []
faults = []
sample = {'定制': (530000, 6000, 0, '演练报价丙'), '购入': (240000, 10000, 10000, '演练报价乙'),
          '租用': (0, 50000, 10000, '演练报价甲')}


def open_page(content, width=1366):
    page = context.new_page()
    page.set_default_timeout(3000)
    page.set_viewport_size(dict(width=width, height=860))
    page.on('pageerror', lambda e: errors.append(str(e)))

    def memory(route):
        requests.append(route.request.url)
        if route.request.url == url:
            return route.fulfill(body=content, content_type='text/html')
        route.abort()

    page.route('**/*', memory)
    page.goto(url)
    page.locator('.state-row, [role=alert]').first.wait_for()
    return page


def btn(name):
    return p.get_by_role('button', name=name, exact=True)


def narrow():
    p.set_viewport_size(dict(width=360, height=800))
    p.wait_for_timeout(200)
    width = p.evaluate('document.documentElement.scrollWidth')
    if width > 360:
        faults.append(('360 overflow', width))
    print('360px layout', width)
    p.set_viewport_size(dict(width=1366, height=860))


def fen(text):
    return Decimal(text.strip('¥').replace(',', '')) * 100


def check(term, data, budget):
    low = min(a + b*term + c for a,b,c,_ in data.values())
    assert p.locator('.cost-spot strong').inner_text() == f'用 {term} 个月'
    assert fen(p.locator('.f-total').inner_text()) == low
    seen = set()
    for row in p.locator('.cost-options details').all():
        name = row.locator('.cost-label bdi').text_content()
        a,b,c,source = data[name]
        total = a + b*term + c
        assert fen(row.locator('.cost-label strong').text_content()) == total
        assert row.get_attribute('class') == ('over' if total > budget else 'best' if total == low else '')
        assert row.locator('p bdi').text_content() == source
        assert fen(row.locator('small').text_content().split('¥')[-1]) == abs(budget-total)
        seen.add(name)
    assert seen == set(data)
    print('month', term, 'least fen', low, 'budget', budget)


def read_inputs():
    return p.locator('.editor input:not([type=file])').evaluate_all('els => els.map(e=>e.value)')


def upload(content, bad=False):
    p.locator('input[type=file]').set_input_files(dict(name='报价.zip', mimeType='application/zip', buffer=content))
    p.wait_for_timeout(110)
    if bad:
        assert p.locator('.editor [role=alert]').is_visible()
    else:
        assert btn('撤销打开').is_visible() and not p.locator('.editor [role=alert]').count()


def download(name):
    with p.expect_download() as ev:
        btn(name).click()
    return ev.value.path().read_bytes()


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path='/usr/bin/chromium', headless=True)
    context = browser.new_context(offline=True, service_workers='block')
    print(browser.version)
    test = context.new_page()
    try:
        test.goto(src.as_uri())
        print('file loaded')
    except Error as err:
        print('file', str(err).split(' at ')[0])
    test.close()
    p = open_page(raw)
    assert '9 份签名有效' in p.locator('.state-row').inner_text()
    narrow()
    p.locator('.cost-options summary').first.click()
    assert '演练报价甲' in p.locator('.cost-options details[open]').inner_text()
    slider = p.get_by_role('slider')
    slider.press('Home')
    for m in range(3,13):
        check(m, sample, 500000)
        if m < 12:
            slider.press('ArrowRight')
    p.locator('.f-area svg').click(position=dict(x=64,y=100))
    check(3,sample,500000)
    report = download('下载原始报告 ↓')
    btn('用自己的报价').click()
    narrow()
    assert not p.locator('.evidence').count()
    fields = p.locator('.limits input')
    row = p.locator('.quote-row').first.locator('input')
    for el, val in [(fields.nth(2),'1000'), (fields.first,'123456789.678'), (row.nth(2),'999999999.999'),
                    (fields.nth(1),'0'), (fields.nth(2),'121'), (row.nth(0),'购入'), (row.nth(4),' ')]:
        old = el.input_value()
        el.fill(val)
        if not btn('下载报价文件').is_disabled() or p.locator('.output').count():
            faults.append(('input accepted', val, el.input_value()))
        el.fill(old)
    # Copy two number lines via Chromium's own keyboard, without clipboard grants.
    p.evaluate("""() => {
        const box = document.createElement("textarea");
        box.value = "12" + String.fromCharCode(10) + "34";
        document.body.appendChild(box);
        box.select();
    }""")
    p.keyboard.press('Control+c')
    p.evaluate("document.querySelector('textarea').remove()")
    for target in (fields.first, fields.nth(1), fields.nth(2), *row.all()[1:4]):
        before = target.input_value()
        target.select_text()
        target.press('Control+v')
        assert target.input_value() == before and '多行' in p.locator('.editor [role=alert]').inner_text()
    print('Six numeric fields rejected multiline paste')
    fields.first.fill('3100.00')
    for pos, val in enumerate(['自用', '3.72','1.02','0.05','个人依据甲']):
        row.nth(pos).fill(val)
    mine = dict(sample)
    del mine['定制']
    mine['自用'] = (372,102,5,'个人依据甲')
    check(3, mine,310000)
    saved = read_inputs()
    zipped = download('下载报价文件')
    with zipfile.ZipFile(io.BytesIO(zipped)) as z:
        assert len(z.namelist()) == 4
        assert json.loads(z.read('方案01.json'))['依据'] == '个人依据甲'
    btn('已审样例').click()
    check(3,sample,500000)
    assert download('下载原始报告 ↓') == report
    btn('再核验一次').click()
    p.get_by_text(re.compile('复核完成')).wait_for()
    p.close()
    p = open_page(raw)
    btn('用自己的报价').click()
    p.locator('.limits input').first.fill('2388.19')
    p.locator('.quote-row').first.locator('input').last.fill('打开前的个人草稿')
    orig = read_inputs()
    upload(zipped)
    upload(zipped)
    assert read_inputs() == saved
    btn('撤销打开').click()
    assert read_inputs() == orig
    print('Two identical ZIP opens, one Undo restores personal draft')
    upload(zipped)
    assert read_inputs() == saved
    btn('撤销打开').click()
    assert read_inputs() == orig
    upload(zipped)
    for bad in (zipped[:-12], zipped.replace(b'3.72', b'4.72'), b'incomplete'):
        assert bad != zipped
        upload(bad, True)
        assert '仍保留当前草稿' in p.locator('.editor [role=alert]').inner_text()
        assert '已打开' not in p.locator('.restore').inner_text()
        assert read_inputs() == saved
    print('bad zip after good',p.locator('.restore').inner_text(),p.locator('.editor [role=alert]').inner_text())
    upload(zipped)
    assert read_inputs() == saved
    btn('撤销打开').click()
    assert read_inputs() == orig
    print('Repeated identical ZIP, then Undo restores pre-import draft',read_inputs()==orig)
    upload(zipped)
    btn('看试算结果 ↓').click()
    check(6,mine,310000)
    btn('修改报价 ↑').click()
    fields = p.locator('.limits input')
    fields.nth(1).fill('1')
    fields.nth(2).fill('120')
    fields.first.fill('4.79')
    slider = p.get_by_role('slider')
    slider.press('Home')
    check(1,mine,479)
    fields.first.fill('4.78')
    check(1,mine,478)
    row = p.locator('.quote-row').first.locator('input')
    for pos in [1,2,3]:
        row.nth(pos).fill('999999999.99')
    mine['自用'] = (99999999999,)*3 + ('个人依据甲',)
    fields.nth(1).fill('120')
    check(120,mine,478)
    narrow()
    p.close()
    part = re.search(b'<script id="data"[^>]*>(.*?)</script>', raw, re.S).group(1)
    for key in ['input/租用.json','browser/COSTS.json',None]:
        data = json.loads(part)
        if key:
            data['files'][key] += ' '
        changed = json.dumps(data).encode() if key else b'{'
        p = open_page(raw.replace(part, changed))
        print('damaged',key,p.locator('[role=alert]').first.text_content())
        assert not p.locator('.output,.evidence').count()
        upload(zipped)
        assert read_inputs() == saved and '未送独审' in p.locator('.state-row').inner_text()
        assert not btn('已审样例').count()
        check(6,
              {**{k:v for k,v in sample.items() if k!='定制'}, '自用':(372,102,5,'个人依据甲')},310000)
        p.close()
    browser.close()
    print('requests',requests,'errors', errors, 'faults',faults)
    assert set(requests)=={url} and not errors and not faults

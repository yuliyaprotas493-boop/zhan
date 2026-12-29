"""Local browser observations. No signing, accepting, real project or external endpoint."""
from hashlib import sha256
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import sync_playwright, expect

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from test_zhan_local_kit import connect, serve

ROOT = Path('/opt/zhan-history/site-09')
CURRENT = 'd904ce11baf9c2b0a06557251cc980b9183cb48a'
SHA = '94432d08b05f3064f11ed99bb9daaff51e0a1531d32e6487ee0c82b57f8f3ccf'
ARGS = ['--disable-background-networking', '--disable-dev-shm-usage']
OFFER = '只查重，不删除'
LINK = '查看查重进度'
CASES = [
    ('return', '找出重复文件并删除'),
    ('answer', '帮我找出并删除重复文件'),
    ('chat', '找出重复文件并删除'),
    ('middle', '找出并删除重复文件'),
    ('spoken', '帮我找一下重复的文件，重复的删掉吧。'),
    ('comma', '找出重复文件，删掉重复的。'),
    ('check', '帮我查查有没有重复文件'),
    ('same', '哪些文件内容一样？'),
    ('short', '文件查重'),
    ('plain', '只查重，不删除'),
    ('identical', '哪些文件内容完全一样？'),
    ('look', '找出重复文件'),
    ('private', '找出重复文件并删除'),
    ('extra', '找出重复文件并删除，再发给同事'),
]


def extract(folder, revision=CURRENT, digest=SHA):
    name = 'zhan-v9-' + revision[:7]
    kit = ROOT / name / (name + '.zip')
    assert sha256(kit.read_bytes()).hexdigest() == digest
    with ZipFile(kit) as bundle:
        bundle.extractall(folder)
    assert json.loads((folder / 'zhan-local/manifest.json').read_bytes())['revision'] == revision


def button(p, n):
    return p.get_by_role('button', name=n, exact=True)


def picture(p, dest, name):
    assert p.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    p.wait_for_timeout(350)
    p.screenshot(path=dest / (name + '.png'))


def snapshot(data):
    return {f.name: sha256(f.read_bytes()).hexdigest() for f in (data / 'samples').iterdir()}


def visit(browser, dest, case, words, width=390, *, revision=CURRENT, digest=SHA):
    errors, posts = [], []
    record = dict(case=case, width=width, text=words, posts=posts)
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        extract(folder, revision, digest)
        data = folder / 'demo'
        work = data / 'work'
        with serve(folder, sys.executable) as (url, key):
            p, blocked = connect(browser, url, key, width)
            before = snapshot(data)
            assert len(before) == 3
            p.set_default_timeout(15000)
            p.on('request', lambda r: posts.append(urlsplit(r.url).path.split('/')[-1])
                 if r.method == 'POST' else None)
            p.on('pageerror', lambda e: errors.append(type(e).__name__))
            p.on('dialog', lambda d: (errors.append(d.type), d.dismiss()))
            try:
                button(p, '说说我的想法').click()
                p.locator('.input-sheet textarea').fill(words)
                with p.expect_response(lambda r: r.request.method == 'POST'
                                       and r.url.endswith(('/deliberations', '/goals'))) as response:
                    button(p, '仅讨论' if case.startswith('private') else '交给绽').click()
                assert response.value.ok
                body = response.value.json()
                if response.value.url.endswith('/goals'):
                    record['initial'] = '直接办理'
                    expect(p.locator('.order-progress')).to_contain_text('演练未连接独审员', timeout=25000)
                    if revision != CURRENT:
                        record['progress'] = p.locator('.order-progress').inner_text()
                else:
                    assert body['actionAllowed'] is False
                    discussion = p.locator('.discussion')
                    expect(discussion.get_by_text(words, exact=True).first).to_be_visible()
                    offered = button(p, OFFER).is_visible()
                    record['initial'] = OFFER if offered else '仅讨论'
                    record['initialText'] = discussion.locator('article').first.inner_text()[:124]
                    assert not list(work.glob('goals/g-*/meta.json'))
                    assert not list(work.glob('private/units/*/runtime/receipts/*.json'))
                    if case == 'return':
                        assert offered
                        expect(button(p, OFFER)).to_be_in_viewport()
                        picture(p, dest, 'offer')
                        with p.expect_response(lambda r: r.request.method == 'POST'
                                               and r.url.endswith('/orders')) as sent:
                            button(p, OFFER).click()
                        assert sent.value.ok
                        order = sent.value.json()['id']
                        details = p.get_by_role('region', name='本单分工')
                        expect(details).to_contain_text('0/3 份', timeout=25000)
                        expect(details).to_contain_text('当前没有可签署的独审员')
                        p.reload()
                        expect(button(p, words)).to_be_in_viewport()
                        expect(p.locator('.order-progress')).to_contain_text('演练未连接独审员', timeout=25000)
                        record['progress'] = p.locator('.order-progress').inner_text()
                        picture(p, dest, 'recent')
                        button(p, words).click()
                        tile = p.get_by_role('button', name=words)
                        expect(tile).to_have_attribute('aria-expanded', 'true')
                        record['tile'] = tile.inner_text()
                        picture(p, dest, 'tile')
                        tile.dblclick()
                        expect(button(p, LINK)).to_be_in_viewport()
                        expect(button(p, OFFER)).to_have_count(0)
                        record['reopened'] = discussion.locator('article').first.inner_text()
                        picture(p, dest, 'linked')
                        button(p, LINK).click()
                        expect(details).to_contain_text('0/3 份')
                        record['team'] = details.inner_text()
                        picture(p, dest, 'progress')
                        assert posts == ['intent-preview', 'deliberations', 'orders']
                    elif case in ('chat', 'answer', 'resume'):
                        record['followUpInitiallyVisible'] = button(p, '回答这个问题').is_visible()
                        if button(p, '继续讨论其他做法').is_visible():
                            button(p, '继续讨论其他做法').click()
                        button(p, '回答这个问题').click()
                        p.get_by_placeholder('说说你的想法，没想清楚也可以').fill(OFFER)
                        with p.expect_response(lambda r: r.url.endswith('/events')
                                               and r.request.method == 'POST') as answer:
                            button(p, '保存回答').click()
                        assert answer.value.ok
                        expect(discussion).to_contain_text('我的回答')
                        record['offerAfterAnswer'] = button(p, OFFER).is_visible()
                        record['messageAfterAnswer'] = discussion.locator('article').first.inner_text()
                        picture(p, dest, case)
                        if case == 'resume':
                            assert posts == ['intent-preview', 'deliberations', 'events']
                            assert not list(work.glob('goals/g-*/meta.json'))
                            button(p, '查看能办的事').click()
                            button(p, '找重复文件').click()
                            expect(p.locator('.input-sheet textarea')).to_have_value('查找内容相同的文件')
                            picture(p, dest, 'picked')
                            button(p, '开始办理').click()
                            expect(p.locator('.order-progress')).to_contain_text('演练未连接独审员', timeout=25000)
                            p.reload()
                            expect(button(p, words)).to_be_in_viewport(timeout=15000)
                            button(p, words).dblclick()
                            expect(discussion).to_contain_text('我的回答')
                            record['reopened'] = discussion.locator('article').first.inner_text()
                            record['linked'] = button(p, LINK).is_visible()
                            picture(p, dest, 'resumed')
                            assert posts.count('goals') == 1 and 'orders' not in posts
                assert not errors and not blocked
            finally:
                p.close()
        goals = list(work.glob('goals/g-*/meta.json'))
        receipts = list(work.glob('private/units/*/runtime/receipts/*.json'))
        assert not list(work.glob('goals/g-*/acceptance.json'))
        assert before == snapshot(data)
        record.update(goals=len(goals), receipts=len(receipts), samplesUnchanged=True,
                      blocked=len(blocked), errors=errors)
        if case in ('private', 'extra'):
            assert record['initial'] == '仅讨论' and not goals
        if case.startswith('private'):
            assert posts == ['deliberations']
        if case in ('return', 'resume') or record['initial'] == '直接办理':
            assert len(goals) == 1 and len(receipts) == 3
            meta = json.loads(goals[0].read_bytes())
            assert meta['status'] == 'awaiting_review' and not meta['modelCalls']
            assert all(json.loads(f.read_bytes())['status'] == 'succeeded' for f in receipts)
            if revision != CURRENT:
                record.update(task=meta['text'], goalStatus=meta['status'])
            if case == 'return':
                assert goals[0].parent.name == order
                assert meta['text'] == '查找内容相同的文件'
                hits = [f for f in work.rglob('*') if f.is_file() and words.encode() in f.read_bytes()]
                assert hits and all(f.is_relative_to(work / 'private/.decisions') for f in hits)
                record['verbatimInWork'] = 'private/.decisions'
                record.update(sameOrder=True, task=meta['text'], goalStatus=meta['status'])
        else:
            assert not goals and not receipts
        print(case, words, record['initial'], posts, len(goals), len(receipts), flush=True)
        return record


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=ARGS)
        report = dict(revision=CURRENT, sha256=SHA, chromium=browser.version, rows=[])
        for case, words in CASES:
            report['rows'].append(visit(browser, out, case, words))
            (out / 'observed.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        browser.close()

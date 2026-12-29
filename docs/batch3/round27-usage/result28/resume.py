"""Follow a new standalone order back to the original conversation without submitting twice."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from check import DIGEST, REVISION, D, save
from visitor import ARGS, OFFER, LINK, button, connect, extract, picture, serve, snapshot

WORDS = '帮我找出并删除重复文件'


def resume(browser, out, folder):
    prior = json.loads((D.parent / 'followup/resume.json').read_bytes())['row']
    assert WORDS == prior['text']
    data = folder / 'demo'
    work = data / 'work'
    posts, errors = [], []
    row = dict(revision=REVISION, sha256=DIGEST, chromium=browser.version,
               text=WORDS, answer=OFFER, posts=posts, errors=errors)
    with serve(folder, sys.executable) as (url, key):
        p, blocked = connect(browser, url, key, 390)
        p.set_default_timeout(15000)
        p.on('request', lambda r: posts.append(urlsplit(r.url).path.split('/')[-1])
             if r.method == 'POST' else None)
        p.on('pageerror', lambda e: errors.append(type(e).__name__))
        p.on('dialog', lambda d: (errors.append(d.type), d.dismiss()))
        before = snapshot(data)
        try:
            button(p, '说说我的想法').click()
            p.locator('.input-sheet textarea').fill(WORDS)
            button(p, '交给绽').click()
            expect(button(p, OFFER)).to_be_in_viewport(timeout=15000)
            button(p, '继续讨论其他做法').click()
            button(p, '回答这个问题').click()
            p.get_by_placeholder('说说你的想法，没想清楚也可以').fill(OFFER)
            button(p, '保存回答').click()
            discussion = p.locator('.discussion')
            expect(discussion).to_contain_text('我的回答')
            row['afterAnswer'] = discussion.locator('article').first.inner_text()
            row['offerAfterAnswer'] = button(p, OFFER).is_visible()
            assert posts == ['intent-preview', 'deliberations', 'events']
            button(p, '查看能办的事').click()
            button(p, '找重复文件').click()
            expect(p.locator('.input-sheet textarea')).to_have_value('查找内容相同的文件')
            picture(p, out, 'picked')
            row['backdrop'] = p.locator('body').inner_text().split('你想办成什么？')[0]
            row['goalsBeforeStart'] = len(list(work.glob('goals/g-*/meta.json')))
            row['receiptsBeforeStart'] = len(list(work.glob('private/units/*/runtime/receipts/*.json')))
            assert not row['goalsBeforeStart'] and not row['receiptsBeforeStart']
            with p.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/goals')) as sent:
                button(p, '开始办理').click()
            assert sent.value.ok
            goal = sent.value.json()['id']
            expect(p.locator('.order-progress')).to_contain_text('演练未连接独审员', timeout=25000)
            p.reload()
            expect(button(p, WORDS)).to_be_in_viewport(timeout=15000)
            with p.expect_response(lambda r: r.request.method == 'GET'
                                   and '/deliberations/' in r.url) as got:
                button(p, WORDS).dblclick()
            expect(discussion).to_contain_text('我的回答', timeout=15000)
            row['reopened'] = discussion.locator('article').first.inner_text()
            linked = got.value.json().get('localOrder', {})
            row.update(existing=linked.get('existing'), sameGoal=linked.get('goalId') == goal,
                       linked=button(p, LINK).is_visible(), reoffer=button(p, OFFER).is_visible())
            picture(p, out, 'resumed')
            if row['linked']:
                expect(button(p, LINK)).to_be_in_viewport()
                button(p, LINK).click()
                details = p.get_by_role('region', name='本单分工')
                expect(details).to_contain_text('0/3 份', timeout=15000)
                row['team'] = details.inner_text()
            assert not errors and not blocked
            assert posts == prior['posts']
        finally:
            p.close()
    goals = list(work.glob('goals/g-*/meta.json'))
    receipts = list(work.glob('private/units/*/runtime/receipts/*.json'))
    assert len(goals) == 1 and goals[0].parent.name == goal
    meta = json.loads(goals[0].read_bytes())
    assert meta['status'] == 'awaiting_review' and not meta['modelCalls']
    assert len(receipts) == 3 and all(json.loads(f.read_bytes())['status'] == 'succeeded' for f in receipts)
    assert not list(work.glob('goals/g-*/acceptance.json'))
    hits = [f for f in work.rglob('*') if f.is_file() and WORDS.encode() in f.read_bytes()]
    assert hits and all(f.is_relative_to(work / 'private/.decisions') for f in hits)
    assert len(before) == 3 and before == snapshot(data)
    row.update(goals=len(goals), receipts=len(receipts), goalStatus=meta['status'],
               samplesUnchanged=True, blocked=len(blocked), verbatimInWork='private/.decisions')
    save(out/'resume.json', row)
    print(row['backdrop'], row['reopened'], row['linked'], row['sameGoal'], posts)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=True)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp)
        extract(root, REVISION, DIGEST)
        browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=ARGS)
        resume(browser, out, root)
        browser.close()

"""Exercise the generated document in offline Chromium. No listening server."""
import argparse
from base64 import b64decode, b64encode
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

import build


def damage(raw):
    return ('A' if raw[0] != 'A' else 'B') + raw[1:]


def expect_build_failure(data):
    with patch.object(build, 'collect', return_value=data):
        try:
            build.render()
        except ValueError as error:
            assert '演练材料有变' in str(error)
        else:
            raise AssertionError('build accepted altered material')


def test_reader(page, width, data, shots):
    expect(page.locator('#reader')).to_be_visible()
    expect(page.locator('#quote')).to_have_text('请帮我检查这些文件，准备交接')
    expect(page.locator('#status')).to_contain_text('尚未')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    if shots:
        page.screenshot(path=shots / f'book-{width}.png', full_page=True)
    page.locator('#verify').click()
    expect(page.locator('#status')).to_have_attribute('data-state', 'ok')
    expect(page.locator('#status')).to_contain_text('11 份签名有效')
    for name in build.SOURCES:
        expect(page.get_by_text(name, exact=True)).to_be_visible()
    for summary in page.locator('#groups summary').all():
        summary.click()
    for raw in set(data['sources'].values()):
        expect(page.locator('pre').filter(has_text=b64decode(raw).decode().strip())).to_be_visible()
    page.locator('#compare summary').click()
    for name in build.REPORTS:
        with page.expect_download() as download:
            page.locator(f'a[download="{name}"]').click()
        assert download.value.suggested_filename == name
        raw = download.value.path().read_bytes()
        assert raw == build.read('browser/' + name)
        for content, state in ((raw, 'ok'), (raw[:-1] + b'X', 'fail'), (raw[:-1], 'fail')):
            with page.expect_file_chooser() as chooser:
                page.locator('#choose').click()
            chooser.value.set_files(dict(name=name, mimeType='application/octet-stream', buffer=content))
            expect(page.locator('#match')).to_have_attribute('data-state', state)
            assert not page.locator('#file').input_value()
    for chapter, photos in data['photos'].items():
        page.locator(f'button[data-round="{chapter}"]').click()
        for encoded in photos:
            photo = page.locator('#photo')
            expect(photo).to_have_attribute('src', 'data:image/png;base64,' + encoded)
            assert photo.evaluate('async p => {await p.decode(); return p.naturalWidth===390 && p.naturalHeight===844}')
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            page.locator('#next').click()
        page.locator('#prev').click()
        page.locator('#zoom').click()
        expect(page.locator('dialog')).to_be_visible()
        expect(page.locator('#full')).to_have_attribute('src', 'data:image/png;base64,' + photos[-1])
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.keyboard.press('Escape')
        expect(page.locator('dialog')).not_to_be_visible()
    assert page.evaluate('localStorage.length + sessionStorage.length') == 0
    assert not page.context.cookies()
    print(f'PASS width={width} signatures, 3 exact downloads, local matches/edits/truncations, 12 photos, zoom, layout')


def run(chromium, shots):
    document = build.render()
    assert document == build.render()
    data = build.collect()
    photo = data['photos']['11'][0]
    damaged = build.collect()
    damaged['photos']['11'][0] = damage(photo)
    expect_build_failure(damaged)
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chromium, args=['--disable-background-networking'])
        print('Chromium', browser.version)
        # Intercept the synthetic origin in memory. Browser policy here disallows file://.
        def open_page(body, width=390, height=844, init=None):
            page = browser.new_page(offline=True, viewport={'width': width, 'height': height})
            page.set_default_timeout(4000)
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
            url = 'http://127.0.0.1/'
            def intercept(route):
                if route.request.url == url and route.request.is_navigation_request():
                    route.fulfill(content_type='text/html; charset=utf-8', body=body)
                else:
                    errors.append(route.request.url[:100])
                    route.abort()
            page.route('**/*', intercept)
            if init:
                page.add_init_script(init)
            page.goto(url)
            return page

        for width,height in ((1366,844), (768,1024), (390,844), (320,660)):
            page = open_page(document, width, height)
            test_reader(page, width, data, shots)
            page.context.close()

        page = open_page(document.replace(photo.encode(), damage(photo).encode()))
        expect(page.locator('#alert')).to_contain_text('损坏')
        expect(page.locator('#reader')).to_be_hidden()
        assert page.locator('a[href][download]').count() == 0
        page.context.close()

        # Go past the payload digest in test copies only. Verification must still fail.
        for target in ['signature', 'receipt', 'HANDOVER.json']:
            altered = build.collect()
            unit = altered['units'][0]
            if target == 'signature':
                version = unit['versions'][0]
                version[target] = damage(version[target])
            elif target == 'receipt':
                raw = b64decode(unit[target]) + b' '
                unit[target] = b64encode(raw).decode()
            else:
                altered['reports'][target] = damage(altered['reports'][target])
            expect_build_failure(altered)
            test_pin = build.sha256(build.serialize(altered).encode()).hexdigest()
            with patch.object(build, 'collect', return_value=altered), patch.object(build, 'PIN', test_pin):
                page = open_page(build.render())
            page.locator('#verify').click()
            expect(page.locator('#status')).to_have_attribute('data-state','fail')
            assert page.locator('a[href][download]').count() == 0
            page.context.close()
            print('PASS rejected modified', target)

        page = open_page(document, init='Object.defineProperty(crypto, "subtle", {value:undefined})')
        expect(page.locator('#alert')).to_contain_text('尚未复验')
        expect(page.locator('#reader')).to_be_hidden()
        page.context.close()
        page = open_page(document, init="""crypto.subtle.importKey = async () => {
             throw new DOMException('unsupported', 'NotSupportedError');
        }""")
        page.locator('#verify').click()
        expect(page.locator('#status')).to_have_attribute('data-state', 'unknown')
        page.context.close()
        browser.close()
    assert not errors, errors
    print('PASS deterministic build, photo damage, unsupported crypto, no other requests or browser errors')
    print(build.sha256(document).hexdigest(), len(document), 'bytes')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--chromium', default='/usr/bin/chromium')
    parser.add_argument('--shots', type=Path)
    args = parser.parse_args()
    if args.shots:
        args.shots.mkdir(exist_ok=True)
    run(args.chromium, args.shots)

"""Compare the public prompts with a separately verified follow-up archive."""
import json
from pathlib import Path
import sys

from playwright.sync_api import sync_playwright
from visitor import ARGS, CASES, visit

REVISION = '871289e1b7aee236c1d2aab5ccc659161e06e658'
DIGEST = '0f4543b9e309df5af4e18e5c56cd42f2b495c455bdbe403b7aea5687d9daa8cb'
BOUNDARIES = [
    ('private-short', '文件查重'),
    ('private-same', '哪些文件内容一样？'),
    ('discuss', '只想聊聊，帮我查查有没有重复文件'),
    ('count', '这四份文件里有没有重复的？'),
    ('subset', '只查前两份文件有没有重复的'),
    ('stop', '先别帮我查查有没有重复文件'),
    ('share', '文件查重，然后发给客户'),
]
ADDITIONAL = [
    ('new', '把重复文件找出来，能删的删掉。'),
    ('question', '有没有重复的文件？'),
    ('request', '请帮忙看看这批文件有没有重复的。'),
]

if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    dest = Path(sys.argv[1])
    dest.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=ARGS)
        report = dict(revision=REVISION, sha256=DIGEST, chromium=browser.version, rows=[])
        for case, words in CASES + BOUNDARIES + ADDITIONAL:
            row = visit(browser, dest, case, words, revision=REVISION, digest=DIGEST)
            report['rows'].append(row)
            (dest / 'observed.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
        browser.close()
    for row in report['rows']:
        if row['case'] in dict(BOUNDARIES):
            assert row['initial'] == '仅讨论' and not row['goals']

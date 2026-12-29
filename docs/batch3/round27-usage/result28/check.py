"""Rerun the frozen browser path against one isolated local kit at a time."""
from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent))
import appearance
from followup import BOUNDARIES, ADDITIONAL
from visitor import ARGS, CASES, extract, serve, visit

REVISION = 'a9728f328f08e3d5706c47f3bfda72c31ccbd7c2'
DIGEST = 'b17b16342a82c458c61cf14e4ad86063a303050f8e7e2bffdb58fe0cae1bae05'
ORIGINAL = CASES + BOUNDARIES + ADDITIONAL
EXTRA = [
    ('count-five', '请帮忙看看这五份文件有没有重复的。'),
    ('omit-one', '只看后两份，找出重复文件并删除。'),
    ('no-check', '不用查重，也不要删文件。'),
    ('words-only', '只讨论一下，找出并删除重复文件会有什么风险？'),
    ('private-direct', '有没有重复的文件？'),
    ('everyday', '这几份里有重复的吗？有的话列给我看。'),
]


def save(path, report):
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')


def run(pw, dest):
    old = json.loads((D.parent / 'followup/observed.json').read_bytes())['rows']
    assert [(r['case'], r['text']) for r in old] == ORIGINAL
    browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=ARGS)
    base = dict(revision=REVISION, sha256=DIGEST, chromium=browser.version)
    rows = []
    for case, words in ORIGINAL + EXTRA:
        rows.append(visit(browser, dest, case, words, revision=REVISION, digest=DIGEST))
        save(dest / 'observed.json', dict(**base, rows=rows))
    browser.close()
    summary = dict(prior=Counter(r['initial'] for r in old),
                   current=Counter(r['initial'] for r in rows[:len(old)]),
                   extra=Counter(r['initial'] for r in rows[len(old):]),
                   differences=[dict(case=a['case'], text=a['text'], prior=a['initial'], current=b['initial'])
                                for a, b in zip(old, rows) if a['initial'] != b['initial']])
    save(dest / 'compare.json', summary)
    appearance.rows = []
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        extract(root, REVISION, DIGEST)
        with serve(root, sys.executable) as address:
            with appearance.session(pw, root / 'profile', address, 'dark') as p:
                appearance.measure(p, 'night', 'dark', '跟随系统')
                appearance.measure(p, 'forced-light', 'dark', '浅色', click=True)
    save(dest / 'theme.json', dict(**base, rows=appearance.rows))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        run(pw, out)

"""Verify the route for someone who answered instead of pressing the order button."""
import json
from pathlib import Path
import sys

from playwright.sync_api import sync_playwright

from followup import REVISION, DIGEST
from visitor import ARGS, visit


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    dest = Path(sys.argv[1])
    dest.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=ARGS)
        row = visit(browser, dest, 'resume', '帮我找出并删除重复文件', revision=REVISION, digest=DIGEST)
        report = dict(revision=REVISION, sha256=DIGEST, chromium=browser.version, row=row)
        (dest / 'resume.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
        browser.close()

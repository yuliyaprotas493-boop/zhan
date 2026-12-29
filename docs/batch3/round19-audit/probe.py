from playwright.sync_api import sync_playwright
from pathlib import Path
import sys,hashlib
src=Path(sys.argv[1]).resolve()
print(hashlib.sha256(src.read_bytes()).hexdigest())
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path='/usr/bin/chromium',headless=True)
 print(b.version)
 c=b.new_context(offline=True)
 p=c.new_page()
 p.on('pageerror',lambda e: print(e))
 p.on('request',lambda req:print(req.url[:60]))
 c.route('**/*',lambda r:r.fulfill(body=src.read_bytes(), content_type='text/html') if r.request.url=='https://offline.invalid/' else r.abort())
 p.goto('https://offline.invalid/')
 p.wait_for_timeout(600)
 print(p.locator('body').inner_text()[:800])
 p.get_by_text('用自己的报价',exact=True).click(timeout=2000)
 for val,i in [('1000',2),('123456789.678',0)]:
  el=p.locator('.limits input').nth(i)
  el.fill(val)
  print(val,el.input_value(),p.locator('.error').all_text_contents(),p.get_by_text('下载报价文件',exact=True).is_enabled())
 b.close()

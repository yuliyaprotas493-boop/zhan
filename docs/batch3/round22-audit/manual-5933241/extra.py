"""Reopen a fresh, detached local kit per viewport. No developer grants."""
from pathlib import Path
import re, json,sys,shutil,os
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect
from test_zhan_local_kit import serve,connect
base=Path(__file__).parent
kit=Path(sys.argv[1])
os.umask(0o077)
def test(width,height,theme):
 with TemporaryDirectory(dir=base) as td:
  root=Path(td)
  shutil.copytree(kit,root/'zhan-local')
  with serve(root,sys.executable) as (url,key):
   p,blocked=connect(browser,url,key,width)
   p.set_viewport_size(dict(width=width,height=height))
   def btn(name):return p.get_by_role("button",name=name,exact=True).first
   def verify(action,step):
    expect(box).to_be_focused()
    text=box.input_value()
    n=1024-len(text)
    expect(p.locator("#wish-count")).to_have_text(("还剩 " if n>=0 else "超出 ")+str(abs(n))+" 字")
    expect(btn(action)).to_be_visible()
    p.wait_for_timeout(250)
    hit=p.locator(".wish-form").evaluate("""form => {
      const targets = [...form.querySelectorAll('button,textarea,output')];
      const issues=[];
      for (const el of targets){
        let {x,y,width:w,height:h}=el.getBoundingClientRect();
        if(x<0||y<0||x+w>innerWidth||y+h>innerHeight)issues.push(el.innerText+' clipped')
        for(const [dx,dy] of [[0.5,0.5],[0.25,0.25],[0.75,0.75]]){
          const other=document.elementFromPoint(x+dx*w,y+dy*h);
          if(!el.contains(other))issues.push([el.innerText,other?.tagName]);
        }
      }
      return issues
     }""")
    if hit or step in ("clear","undo","over"):
     p.screenshot(path=str(base/f"{width}-{height}-{theme}-{step}.png"))
    print(width,height,theme,step,len(text),action,"geometry",hit,flush=True)
   p.get_by_label("菜单与对话").click()
   btn(theme).click()
   p.keyboard.press("Escape")
   expect(p.get_by_label("工具抽屉")).to_have_count(0)
   btn("说说我的想法").click()
   box=p.locator("textarea:visible")
   post=[]
   p.on('request',lambda q: post.append(urlsplit(q.url).path) if q.method=='POST' else None)
   box.fill("  原稿🙂第一行")
   p.keyboard.press("Enter")
   p.keyboard.insert_text("第二行　🥣  ")
   orig="  原稿🙂第一行\n第二行　🥣  "
   expect(box).to_have_value(orig)
   verify("清空","clear")
   if width<800:btn("清空").tap()
   else:btn("清空").click()
   expect(box).to_have_value("")
   verify("撤销清空","undo")
   btn("撤销清空").press("Enter")
   expect(box).to_have_value(orig)
   verify("清空","restored")
   btn("清空").press("Enter")
   p.keyboard.insert_text("这是改写")
   expect(box).to_have_value("这是改写")
   expect(btn("撤销清空")).to_have_count(0)
   box.fill("")
   expect(btn("撤销清空")).to_have_count(0)
   box.fill("字"*1024+"🙂")
   verify("清空","over")
   expect(btn("仅讨论")).to_be_disabled()
   btn("清空").click()
   btn("撤销清空").click()
   expect(box).to_have_value("字"*1024+"🙂")
   expect(btn("仅讨论")).to_be_disabled()
   btn("清空").click()
   box.fill("重新起草")
   btn("清空").click()
   btn("撤销清空").click()
   expect(box).to_have_value("重新起草")
   assert not post and not blocked
   pending=[]
   p.route("**/api/stage-e/deliberations",lambda route:pending.append(route) if route.request.method=='POST' else route.continue_())
   btn("仅讨论").click()
   for _ in range(30):
    if pending:break
    p.wait_for_timeout(100)
   assert len(pending)==1
   expect(btn("清空")).to_be_disabled()
   expect(box).to_be_disabled()
   expect(btn("取消")).to_be_disabled()
   p.screenshot(path=str(base/f"{width}-{height}-{theme}-busy.png"))
   btn("清空").click(force=True)
   expect(box).to_have_value("重新起草")
   pending[0].continue_()
   expect(p.locator("textarea:visible")).to_have_count(0)
   expect(p.get_by_text("重新起草",exact=True).first).to_be_visible()
   assert post==["/api/stage-e/deliberations"] and not blocked
   print(width,height,theme,"PASS Enter, multiline emoji restore, focus, replacement, counters, delayed save and busy protection",flush=True)
   p.context.close()
with sync_playwright() as pw:
 browser=pw.chromium.launch(executable_path='/usr/bin/chromium',headless=True)
 try:
  for width,height in [(320,568),(390,844),(1366,844)]:
   for theme in ("深色","浅色"):
    test(width,height,theme)
 finally:browser.close()

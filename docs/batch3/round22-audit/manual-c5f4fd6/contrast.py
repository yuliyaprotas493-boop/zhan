from playwright.sync_api import sync_playwright,expect
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image
from collections import Counter
from test_zhan_local_kit import serve,connect
import shutil,sys,os,hashlib
base=Path(__file__).parent
os.umask(0o077)
def lum(rgb):
 values=[v/255 for v in rgb]
 return sum(w*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4) for v,w in zip(values,[.2126,.7152,.0722]))
def test(theme):
 with TemporaryDirectory(dir=base) as td:
  root=Path(td)
  shutil.copytree(sys.argv[1],root/"zhan-local")
  with serve(root,sys.executable) as (url,key):
   p,blocked=connect(browser,url,key,320)
   p.set_viewport_size(dict(width=320,height=568))
   def btn(name):return p.get_by_role("button",name=name,exact=True).first
   p.get_by_label("菜单与对话").click()
   btn(theme).click()
   p.keyboard.press("Escape")
   btn("说说我的想法").click()
   p.locator("textarea:visible").fill("第一行🙂\n第二行")
   for action in ["清空","撤销清空"]:
    el=btn(action)
    expect(el).to_be_visible()
    p.wait_for_timeout(550)
    path=base/f"{theme}-{action}.png"
    p.screenshot(path=str(path))
    x,y,w,h=(round(el.bounding_box()[k]) for k in ["x","y","width","height"])
    img=Image.open(path)
    colors=Counter(img.getpixel((i,j))[:3] for i in range(x,x+w) for j in range(y+6,y+h-6))
    bg,fg=(c for c,_ in colors.most_common(2))
    a,b=sorted([lum(bg),lum(fg)])
    ratio=(b+.05)/(a+.05)
    print(theme,action,"px",w,h,"bg",bg,"fg",fg,"ratio",round(ratio,3),hashlib.sha256(path.read_bytes()).hexdigest(),flush=True)
    el.tap()
   assert not blocked
   p.context.close()
with sync_playwright() as pw:
 browser=pw.chromium.launch(executable_path="/usr/bin/chromium",headless=True)
 for theme in ["浅色","深色","暖纸"]:test(theme)
 browser.close()

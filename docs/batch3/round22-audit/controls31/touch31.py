import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parents[1]/"manual-2cd3940"))
import device
from device import session,expect,urlsplit
w=device.width=int(sys.argv[2]);h=device.height={320:640,390:844,1280:800}[w]
with session(sys.argv[1]) as p:
    print(p.viewport_size,p.context.browser.version)
    p.set_default_timeout(5500)
    b=lambda t:p.get_by_role("button",name=t,exact=True)
    tap=lambda t:b(t).tap()
    def view(t):
        p.wait_for_timeout(450)
        p.screenshot(path=f'{w}-{t}.png')
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
    def visible(name):
        assert b(name).evaluate("""e=>{let r=e.getBoundingClientRect();return r.left>=0 && r.top>=0 && r.right<=innerWidth+1 && r.bottom<=innerHeight+1 && e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}"""),name
    changes=[]
    p.on("request",lambda r:changes.append((r.method,urlsplit(r.url).path)) if r.method!="GET" else None)
    view("first")
    for s in ["菜单与对话","记一件事","打开快捷轮盘"]:visible(s)
    tap("打开快捷轮盘");tap("全局")
    home=p.get_by_role("heading",name="全局",exact=True)
    def check_area():
        for control in ["返回上一页","添加附件","发送"]:
            visible(control)
        data=b("返回上一页").evaluate("""e=>{let r=e.getBoundingClientRect(),ok=0;
           for(let i of [.2,.5,.8]) for(let j of [.2,.5,.8])
             if(e.contains(document.elementFromPoint(r.left+r.width*i,r.top+r.height*j)))ok++;
           return [r.x,r.y,r.width,r.height,ok,getComputedStyle(e).color]}""")
        print("Return x y w h hit color",data)
        assert data[4]==9
        assert text.bounding_box()["width"]>48
    def open_chat(theme,density):
        expect(home).to_be_visible()
        tap("菜单与对话")
        for use,choices in [(theme,["深色","浅色","暖纸"]),(density,["紧凑","舒展"])]:
            tap(use)
            print("Selected",use)
        tap("打开对话 · 创作 · 脉络")
        expect(b("返回上一页")).to_be_visible()
        p.wait_for_timeout(400)
        visible("返回上一页")
        check_area()
    draft='别发送这句🙂\n未写完'
    text=p.get_by_role("textbox")
    open_chat("深色","紧凑")
    text.fill(draft)
    view("draft")
    visible("返回上一页")
    check_area()
    tap("返回上一页")
    expect(home).to_be_visible()
    open_chat("浅色","舒展")
    expect(text).to_have_value(draft)
    print("Return tap, draft intact",changes)
    p.keyboard.press("Escape")
    expect(home).to_be_visible()
    open_chat("深色","舒展")
    expect(text).to_have_value(draft)
    print("Escape, draft intact",changes)
    s=p.context.new_cdp_session(p)
    def move(start,end):
        pos=lambda x:[dict(x=int(w*x),y=int(h*.5))]
        for i in range(13):
            s.send("Input.dispatchTouchEvent",dict(type="touchStart" if not i else "touchMove",touchPoints=pos(start+(end-start)*i/12)))
            p.wait_for_timeout(25)
        s.send("Input.dispatchTouchEvent",dict(type="touchEnd",touchPoints=[]))
        p.wait_for_timeout(650)
        print(p.locator("body").aria_snapshot()[:260])
    move(.85,.15)
    expect(b("脉络")).to_have_attribute("aria-pressed","true")
    view("swipe")
    move(.15,.85)
    expect(b("对话")).to_have_attribute("aria-pressed","true")
    expect(text).to_have_value(draft)
    visible("返回上一页")
    check_area()
    tap("返回上一页")
    expect(home).to_be_visible()
    assert not changes,changes
    print("Zero writes")

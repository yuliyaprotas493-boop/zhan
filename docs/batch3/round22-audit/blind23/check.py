import sys, tempfile, re
from pathlib import Path
from localui import session, expect

def run(p, folder):
    def button(name):
        return p.get_by_role('button',name=name,exact=True)
    def snap(tag):
        file = folder/(tag+'.png')
        p.screenshot(path=file)
        return file
    print('Chromium',p.context.browser.version,p.viewport_size)
    expect(button('说说我的想法')).to_be_visible()
    changes=[]
    def observe(req):
        if req.method not in ('GET','HEAD','OPTIONS'):
            changes.append((req.method,req.resource_type))
    p.on('request',observe)
    from PIL import Image
    def reading(tag,scheme):
        p.emulate_media(color_scheme=scheme)
        p.wait_for_timeout(750)
        assert p.evaluate("matchMedia('(prefers-color-scheme: dark)').matches")== (scheme=='dark')
        expect(button('说说我的想法')).to_be_visible()
        im=Image.open(snap(tag)).convert('RGB')
        box=im.crop((460,100,820,735))
        mean=box.convert('L').resize((1,1)).getpixel((0,0))
        most=max(box.getcolors(360*635))[1]
        print(tag,scheme,'brightness',mean,'main color',most)
        return mean,most
    a=reading('day','light')
    b=reading('night','dark')
    c=reading('morning','light')
    button('菜单与对话').click()
    button('暖纸').click()
    if button('暖纸').is_visible():
        p.keyboard.press('Escape')
    d=reading('manual','light')
    e=reading('manual-night','dark')
    assert a[0]>150 and b[0]<120 and c[0]>150,'任务页没有随系统在浅色与深色之间来回切换'
    assert c[1]!=d[1],'手动选择暖纸未改变页面主色'
    assert d[1]==e[1] and abs(d[0]-e[0])<=3,'手选暖纸后仍随系统改变'

if __name__=='__main__':
    output=Path(sys.argv[2]) if len(sys.argv)>2 else Path(tempfile.mkdtemp())
    output.mkdir(exist_ok=True,parents=True)
    assert not any(output.iterdir()),'输出目录非空'
    with session(sys.argv[1]) as page:
        try:
            run(page,output)
        except AssertionError as exc:
            page.screenshot(path=output/'failure.png')
            print('FAIL',exc)
            sys.exit(1)
    print('PASS')

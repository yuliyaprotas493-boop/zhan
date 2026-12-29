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
    button('菜单与对话').tap()
    button('打开对话 · 创作 · 脉络').tap()
    field=p.get_by_role('region',name='对话空间').get_by_role('textbox')
    field.tap()
    def measure(label,value):
        p.wait_for_timeout(500)
        expect(field).to_have_value(value)
        snap(label)
        report=field.evaluate("""e=>{
            const b=e.getBoundingClientRect()
            return {height:e.clientHeight,content:e.scrollHeight,top:b.top,bottom:b.bottom,
              viewport:window.innerHeight,row:parseFloat(getComputedStyle(e).lineHeight)||0}
        }""")
        print(label,report,'writes',changes)
        expect(button('发送')).to_be_in_viewport()
        assert report['top']>=0 and report['bottom']<=report['viewport']+1,'输入区部分超出屏幕'
        return report
    first='苹果两斤'
    more='\n一盒牛奶\n红茶一包\n全麦面包'
    p.keyboard.insert_text(first)
    small=measure('one',first)
    p.keyboard.insert_text(more)
    tall=measure('four',first+more)
    for char in more:
        p.keyboard.press('Backspace')
    again=measure('back',first)
    assert not changes,'只在编辑时发生了写入请求'
    assert tall['height']>small['height'] and tall['height']+1>=tall['content'] and tall['height']+2>=4*tall['row'],'四行文字仍不能同时完整显示'
    assert abs(again['height']-small['height'])<=2,'删除后没有恢复到短输入框'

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

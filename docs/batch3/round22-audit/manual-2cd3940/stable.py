from device import session,expect
import device,sys
device.width=320; device.height=640
with session(sys.argv[1]) as p:
    b=lambda t:p.get_by_role("button",name=t,exact=True)
    click=lambda t:b(t).click()
    articles=["山里出游","山里摄影","市内读书","市内运动"]
    writes=[]
    p.on("request",lambda r:writes.append(r.method) if r.method!="GET" else None)
    for i,t in enumerate(articles):
        click("记一件事")
        p.get_by_role("textbox").fill(t)
        click("仅讨论")
        if i in (1,2):click("暂时放下")
        click("返回")
        expect(b(t)).to_be_visible()
    s=p.get_by_role("searchbox")
    def show(search,expected,a,z):
        s.fill(search)
        p.wait_for_timeout(500)
        print('at 500ms',p.get_by_role('main').inner_text())
        p.wait_for_timeout(850)
        labels=p.get_by_role("heading",level=2).all_inner_texts()
        active=[i for i,t in enumerate(articles) if b(t).is_visible()]
        print(repr(search),labels,active,"writes",len(writes))
        assert active==expected
        assert [v.replace(' ','') for v in labels]==[f"{t}（{n}）" for t,n in [("还在考虑",a),("暂时放下",z)] if n],labels
    show("",[0,1,2,3],2,2)
    show("山里",[0,1],1,1)
    p.screenshot(path="stable.png")
    show("摄影",[1],0,1)
    show("没有这条",[],0,0)
    show("",[0,1,2,3],2,2)
    assert len(writes)==6
    b(articles[0]).dblclick()
    click("暂时放下")
    click("返回")
    show("",[0,1,2,3],1,3)
    show("山里",[0,1],0,2)
    show("",[0,1,2,3],1,3)
    assert len(writes)==7

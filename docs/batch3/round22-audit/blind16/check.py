from localui import session,sys,Path,expect
kit=sys.argv[1] if len(sys.argv)>1 else "../zhan-v9-87f4447/zhan-local"
with session(kit) as p:
    draft="周六想和同事去露营，还得问问"
    posts=[]
    p.on("request",lambda r:posts.append(r.url.split("?")[0].split("/")[-1]) if r.method=="POST" else None)
    p.get_by_role("button",name="说说我的想法").click()
    box=p.get_by_role("textbox",name="你想办成什么？")
    box.fill(draft)
    p.wait_for_timeout(1200)
    print("刷新前",repr(box.input_value()))
    p.screenshot(path="before.png")
    p.reload()
    expect(p.get_by_role("heading",name="任务",exact=True)).to_be_visible()
    p.wait_for_timeout(600)
    if not box.is_visible():
        p.get_by_role("button",name="说说我的想法").click()
    expect(box).to_be_visible()
    p.wait_for_timeout(350)
    print("刷新后",repr(box.input_value()),"POST",posts)
    print(p.locator("body").aria_snapshot())
    p.screenshot(path="after.png")
    assert box.input_value()==draft,"刷新后未恢复草稿"
    box.press("End")
    p.keyboard.insert_text("大家的时间。")
    expect(box).to_have_value(draft+"大家的时间。")
    print("续写后",repr(box.input_value()),"POST",posts)
    assert "goals" not in posts and "discussions" not in posts
print("PASS")

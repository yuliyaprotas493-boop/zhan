from localui import session,sys,expect
import re
def check(p):
    p.get_by_label("菜单与对话").click()
    choices=["深色","暖纸","浅色"]
    results=[]
    for i,t in enumerate(choices):
        p.get_by_text(t,exact=False).first.click()
        p.wait_for_timeout(450)
        p.screenshot(path=f"theme{i}.png")
        tree=p.locator("body").aria_snapshot()
        print(t,tree)
        selected=[q for q in choices if any(q in row and re.search(r"\[(?:checked|pressed|selected|current)\]|已选|当前使用|使用中|正在用",row) for row in tree.splitlines())]
        print("无障碍选中项",selected)
        results.append(selected==[t])
    assert all(results),"当前主题的选中状态不能从逐项信息判断"
if __name__=="__main__":
    with session(*sys.argv[1:]) as p:
        print("Chromium",p.context.browser.version,p.viewport_size)
        check(p)

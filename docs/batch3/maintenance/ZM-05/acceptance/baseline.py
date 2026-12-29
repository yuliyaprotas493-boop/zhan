"""Installed V9: try opening an engineering project from the personal page."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import re
import sys
import traceback
from playwright.sync_api import expect, sync_playwright

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"ZM-04/acceptance/touch"))
from touch import button,first_run,kit,visit,shot,row

IDEA="给名册增加按姓名查找"
TITLE="纸页名册"
OTHER="周末去山里看日出"


def fixtures(app,base):
    docs=base/"copy"
    (docs/"guide").mkdir(parents=True)
    (docs/"roster.md").write_text("名册样例碧桃\n")
    (docs/"guide"/"help.txt").write_text("帮助样例银杏\n")
    identities={}
    for role in ("engineer","reviewer"):
        data=kit.run(app,"identity","--role",role,"--member","fixture-"+role,
                     "--family","test-"+role,"--home",base/role)
        public=Path(data["public"])
        assert public.name=="public.json" and public.parent==base/role
        identities[role]=public
    print("备妥两名可弃测试角色的公开身份与两份测试文件。",flush=True)
    return docs,identities


def record(p,text=IDEA):
    button(p,"记一件事").tap()
    p.locator("textarea:visible").fill(text)
    with p.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/deliberations")) as resp:
        button(p,"仅讨论").tap()
    assert resp.value.ok and resp.value.json()["actionAllowed"] is False
    expect(p.locator(".discussion h3").first).to_have_text(text)


def inspect_old(p,out,name):
    expect(button(p,"工程项目")).to_have_count(0)
    assert p.locator("input[type=file]").count()==0
    labels=p.get_by_role("button").evaluate_all("es=>es.map(e=>e.getAttribute('aria-label')||e.innerText)")
    assert not re.search(r"https?://|[A-Za-z0-9_-]{32,}",str(labels))
    print(name,"文件选择项 0，按钮",labels,flush=True)
    shot(p,out,name)


def main(app,out):
    assert __debug__ and os.nice(0)>=9
    os.umask(0o077)
    expect.set_options(timeout=20000)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        os.environ.update(HOME=tmp,TMPDIR=tmp,XDG_DATA_HOME=tmp+"/.local/share")
        base=Path(tmp)
        root=base/".local/share/zhan/personal"
        rev=kit.run(app,"check")["revision"]
        assert re.fullmatch("17091ceb[0-9a-f]{32}",rev)
        print("版本",rev,flush=True)
        fixtures(app,base)
        b=pw.chromium.launch(executable_path="/usr/bin/chromium",headless=True,
                             args=["--disable-background-networking","--no-proxy-server"])
        print("Chromium",b.version,flush=True)
        with first_run.serve(app,root,"default",{}) as links,visit(b,next(links),390,1) as p:
            expect(button(p,"说说我的想法")).to_be_visible()
            inspect_old(p,out,"home")
            record(p)
            p.get_by_text("想改软件，怎样另开工程项目？",exact=True).tap()
            expect(p.locator(".discussion")).to_contain_text("在本机终端另开工程目录")
            p.wait_for_timeout(650)
            inspect_old(p,out,"help")
            print("开项指引",p.locator(".discussion details[open]").first.inner_text().replace("\n"," "),flush=True)
            button(p,"返回").tap()
            expect(row(p,IDEA)).to_be_visible()
            button(p,"菜单与对话").tap()
            expect(button(p,"成员名册")).to_be_visible()
            p.wait_for_timeout(550)
            inspect_old(p,out,"menu")
        b.close()
        first_run.no_work(root)
        result=kit.run(app,"orders","--data",root)
        assert result["limit"]==0 and not result["goals"]
        print("个人空间额度 0，工单 0。",flush=True)


if __name__=="__main__":
    try:
        main(*(Path(x).resolve(strict=True) for x in sys.argv[1:]))
    except Exception as exc:
        print(type(exc).__name__,[(Path(x.filename).name,x.lineno) for x in traceback.extract_tb(exc.__traceback__)][:5])
        sys.exit(1)

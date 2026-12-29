"""Exercise accepted worktrees in the installed browser, on a frozen disposable ZM-09 fixture."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json
import os
from pathlib import Path
import subprocess

from playwright.sync_api import expect
from test_zhan_version_candidate_qa import (
    BEGIN, SHELF, FixturePage, button, fixture_accept_once, inspect, intact, launch_project,
    ledger, make_case, project_path, proof_snapshot, receive, run, session,
)

TITLE = "并行修改 · 本机 Git 工位"
ROUTE = SHELF+"/worktrees/"


def call(w, action, target, expected=200):
    page=w.page
    assert w.expected is None
    w.expected=ROUTE+action
    with page.expect_response("**"+w.expected,timeout=180000) as captured:
        target.click(timeout=60000)
    response=captured.value
    assert response.status==expected and w.expected is None, (action,response.status)
    data=response.request.post_data_json
    extra=set() if action=="list" else {"expected","station"}
    assert set(data)=={"session","goal","capsuleSha256","trial"}|extra
    print("worktrees", action, data.get("station",""), response.status, flush=True)
    if expected==200:
        result=response.json()
        assert all(result[k]==data[k] for k in ("goal","capsuleSha256","trial"))
        return result


def save(p, root, tag):
    area=p.locator(".git-worktrees")
    area.scroll_into_view_if_needed()
    assert p.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    p.screenshot(path=root/(tag+".png"),animations="disabled")


def checkout(home, station, files):
    tree=Path(station["path"])
    assert tree.is_absolute() and tree.resolve()==tree and tree.is_relative_to(home/".local/share/zhan")
    assert station["state"]=="ready" and station["dirty"] is False and station["ahead"]==0
    assert station["branch"]=="zhan/w-"+str(station["number"])
    assert all((tree/name).read_bytes()==raw for name,raw in files.items())
    return tree


def commit(tree):
    for args in (("add","--","README.md"),("commit","-m","edit "+tree.name),("rev-parse","HEAD")):
        row=subprocess.run(["/usr/bin/git","-c","user.name=Test User","-c","user.email=test@zhan.invalid",*args],
                           capture_output=True,check=True,cwd=tree,timeout=35,
                           env=dict(PATH=os.defpath,HOME="/dev/null",GIT_CONFIG_NOSYSTEM="1"))
    return row.stdout.strip().decode("ascii")


def scenario(root, app, home, browser, cli, versions, row):
    row.update(liveDispatch=False,restart={})
    first=make_case(versions,0)
    source=home/"source"
    first.prepare(source)
    with session(app,home,browser,1280,row["application"],root,watcher=FixturePage) as w:
        p=w.page
        view=launch_project(w,first,source,row)
        parent=project_path(home,view)
        intact(home,parent,first)
        (home/"reviewer-public.json").write_text(json.dumps(view["reviewer"]))
        gid=w.issue(first.wish)
        receive(w,parent,home,cli,view,first,gid,row["first"],versions)
        expect(p.get_by_text(TITLE,exact=True)).to_have_count(0)
        fixture_accept_once(w,home,parent,row)
        before=proof_snapshot(parent,gid)
        expect(button(p,BEGIN)).to_be_visible(timeout=60000)
        empty=call(w,"list",p.get_by_text(TITLE,exact=True))
        assert empty["available"] and empty["stations"]==[] and empty["base"] is None
        one=call(w,"create",button(p,"新建工位 1"))
        two=call(w,"create",button(p,"新建工位 2"))
        assert one["base"]==two["base"]==one["stations"][0]["head"]
        a,b=trees=[checkout(home,s,versions["first"]) for s in two["stations"]]
        assert a.parent==b.parent and a!=b and a.parent!=parent
        expected=[]
        for index,tree in enumerate(trees):
            content=versions["first"]["README.md"]+("\n独立修改 "+tree.name+"\n").encode()
            (tree/"README.md").write_bytes(content)
            expected.append(content)
            if not index:
                assert (b/"README.md").read_bytes()==versions["first"]["README.md"]
        dirty=call(w,"list",button(p,"刷新工位"))
        assert [s["dirty"] for s in dirty["stations"]]==[True,True]
        expect(p.get_by_text("请先提交改动，再刷新和归档。",exact=True)).to_have_count(2)
        expect(button(p,"归档工位 1")).to_have_count(0)
        save(p,root,"dirty")
        with ThreadPoolExecutor(max_workers=2) as pool:
            heads=list(pool.map(commit,trees))
        assert len(set(heads))==2
        final=call(w,"list",button(p,"刷新工位"))
        assert [s["head"] for s in final["stations"]]==heads
        assert all(s["ahead"]==1 and s["dirty"] is False for s in final["stations"])
        expect(button(p,"归档工位 2")).to_be_visible()
        save(p,root,"parallel")
        archived=call(w,"archive",button(p,"归档工位 2"))
        assert [s["state"] for s in archived["stations"]]==["ready","archived"]
        assert all((tree/"README.md").read_bytes()==raw for tree,raw in zip(trees,expected))
        row.update(base=one["base"],heads=heads,dirtyArchiveBlocked=True,desktopPosts=w.posts)
    with session(app,home,browser,390,row["restart"],root,watcher=FixturePage) as w:
        p=w.page
        with p.expect_response("**"+SHELF,timeout=120000):
            button(p,"工程项目").click()
        prior=inspect(p,view,1)
        assert w.change("确认打开工程","reopen")==dict(id=prior["id"],preview=prior["preview"])
        w.detail(gid)
        again=call(w,"list",p.get_by_text(TITLE,exact=True))
        assert again["stations"]==archived["stations"] and again["stamp"]!=archived["stamp"]
        restored=call(w,"restore",button(p,"恢复工位 2"))
        assert restored["stations"]==final["stations"]
        expect(button(p,"归档工位 2")).to_be_visible()
        save(p,root,"restored")
        row["mobilePosts"]=w.posts
    assert all((tree/"README.md").read_bytes()==raw for tree,raw in zip(trees,expected))
    intact(home,parent,first)
    assert before==proof_snapshot(parent,gid)
    assert ledger(parent)==dict(development_orders=1,development_reuse=0,development_returns=0)
    row.update(unchanged=before,independentCommits=2,restoredAfterRestart=True,passed=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app",type=Path)
    parser.add_argument("revision")
    parser.add_argument("sha256")
    parser.add_argument("out",type=Path)
    args=parser.parse_args()
    run(args.app.resolve(),args.out,args.revision,args.sha256,partial(scenario,args.out.parent))

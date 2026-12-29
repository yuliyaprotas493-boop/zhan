"""One actual project. Read-only inspection may be resumed separately, never send twice."""
import os, re, json, base64
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from test_zhan_project_switch import (API,SHELF,LocalPage,session,button,run,read_json,sha,shot,wait_for,
                                      sync_playwright,expect)
os.umask(0o077)
root=Path(__file__).parent.resolve()
app=root/"zhan-project-f8aff785/zhan-project/start.py"
home=root/"zm16-work"
source=root/"zm16-sources"
out=root/"zm16-opening"
latch=root/"zm16-single-attempt"
name="绽 · 找到等我核对的回件"
info=root/"zm16-before.json"
keys={role:root/f"zm16-{role}-public.json" for role in ("engineer","reviewer")}
prefix="commissions/engineering/"
goal_path=re.compile(API+r"workspaces/g-[a-f0-9]{10}")

class Watch(LocalPage):
    def guard(self,route):
        request=route.request
        u=urlsplit(request.url)
        if (request.method=="POST" and u.scheme=="http" and u.netloc==self.origin and
                not u.query and not u.fragment and u.path.startswith(SHELF+"/"+prefix)):
            op=u.path[len(SHELF)+1:]
            if op in self.allow and op not in self.posts and op in {prefix+"projects",prefix+"prepare",prefix+"create"}:
                if op==prefix+"create":
                    assert latch.exists() and self.switch
                self.posts.append(op)
                self.events.append(op)
                return route.continue_()
        return super().guard(route)

def inventory(directory):
    return {str(f.relative_to(directory)):sha(f.read_bytes()) for f in directory.rglob("*") if f.is_file()}

def projects():
    return list((home/".local/share/zhan").glob("zhan-projects-*/*/project"))

def issue(browser):
    assert not latch.exists()
    assert sha(info.read_bytes())=="cb075946333d0894dd85300855cb544a819487b378f35655623bf72f7e0923b7"
    ref=read_json(info)
    assert ref["orders"]==1 and ref["liveDispatch"] is ref["ownerAccepted"] is False
    assert sha((root/"zm16-wish.txt").read_bytes())==ref["wish"]
    assert sha((root/"zm16-criteria.md").read_bytes())==ref["qa"]
    original=(root/"zm16-wish.txt").read_text().removesuffix("\n")
    assert original==original.strip() and "\n" not in original
    assert inventory(source)==ref["originals"] and len(ref["originals"])==55
    assert {role:sha(f.read_bytes()) for role,f in keys.items()}==ref["identities"]
    assert sha((app.parents[1]/"zhan-project-f8aff785.zip").read_bytes())==ref["package"]
    assert run(app,"check")["revision"]==ref["revision"]
    home.mkdir()
    out.mkdir()
    t0=monotonic()
    record=dict(case="ZM-16",title=name,revision=ref["revision"],original=original,ownerAccepted=False,liveDispatch=False,
                chromium=browser.version,viewport=[390,844],files=len(ref["originals"]),desktop={},scope=sha(info.read_bytes()))
    def save(phase):
        record[phase+"Ms"]=round((monotonic()-t0)*1000)
        with (out/(phase+".json")).open("x") as f:
            print(json.dumps(record,ensure_ascii=False,indent=2),file=f)
        print(phase,record[phase+"Ms"],record.get("goal",""),flush=True)
    with session(app,home,browser,390,record["desktop"],out,watcher=Watch) as w:
        p=w.page
        w.events=[]
        def local():
            current=p.evaluate("async () => (await fetch('/api/stage-e/integration',{cache:'no-store'})).json()")
            assert current["liveDispatch"] is False
        local()
        shot(p,out/"01-home.png")
        w.allow.append("deliberations")
        button(p,"说说我的想法").click()
        p.locator("textarea:visible").fill(original)
        button(p,"仅讨论").click()
        panel=p.locator(".discussion")
        expect(panel).to_contain_text(original,timeout=60000)
        assert w.posts==["launch","deliberations"] and not w.reads and not projects()
        expect(button(panel,"交给受托工程")).to_be_visible()
        shot(p,out/"02-discussion.png")
        save("idea")
        w.allow.append(prefix+"projects")
        with p.expect_response("**"+SHELF+"/"+prefix+"projects",timeout=120000) as listing:
            button(panel,"交给受托工程").click()
        assert listing.value.ok and listing.value.json()==dict(items=[],blocked=0)
        button(p,"新建工程").click()
        p.get_by_label("项目名称",exact=True).fill(name)
        expect(p.get_by_label("工单上限",exact=True)).to_have_value("1")
        p.get_by_label("选择源码目录",exact=True).set_input_files(source)
        p.get_by_label("工程作者公开身份",exact=True).set_input_files(keys["engineer"])
        p.get_by_label("独审员公开身份",exact=True).set_input_files(keys["reviewer"])
        w.allow.append(prefix+"prepare")
        with p.expect_response("**"+SHELF+"/"+prefix+"prepare",timeout=120000) as response:
            button(p,"核对授权范围").click()
        assert response.value.ok
        preview=response.value.json()
        prepared=response.value.request.post_data_json
        assert set(prepared)=={"form","revision","session","topicId"}
        assert preview["topicId"]==prepared["topicId"] and preview["revision"]==prepared["revision"]
        assert preview["text"]==original and preview["creating"] is True
        view=preview["project"]
        form=prepared["form"]
        assert set(form)=={"title","engineer","reviewer","orders","files"}
        assert view["remaining"]==form["orders"]==view["orders"]==1 and form["title"]==view["title"]==name
        assert {f["path"]:f["sha256"] for f in form["files"]}==ref["originals"]
        assert {f["path"]:f["sha256"] for f in view["files"]}==ref["originals"]
        assert len(form["files"])==len(view["files"])==55
        for item in form["files"]:
            assert item["size"]==(source/item["path"]).stat().st_size
        expect(button(p,"授权新建并交办")).to_be_visible()
        dialog=p.get_by_role("dialog").last
        text=dialog.inner_text()
        assert original in text and name in text
        for role,path in keys.items():
            assert view[role]==form[role]==read_json(path)
            assert form[role]["member"] in text and form[role]["public_key"] in text
            record[role]=form[role]["member"]
        assert all(path in text for path in ref["originals"])
        assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        assert not projects() and w.events==[prefix+"projects",prefix+"prepare"]
        record["topicId"]=prepared["topicId"]
        record["noteRevision"]=prepared["revision"]
        record["before"]={"projects":0,"orders":0,"limit":1}
        shot(p,out/"03-scope.png")
        button(p,"授权新建并交办").scroll_into_view_if_needed()
        shot(p,out/"04-approval.png")
        save("preview")
        with latch.open("x") as f:
            print(ref["wish"],file=f)
            f.flush()
            os.fsync(f.fileno())
        start=monotonic()
        before=w.origin
        def newresponse(resp):
            return resp.ok and urlsplit(resp.url).netloc!=before
        with p.expect_response(lambda r:newresponse(r) and goal_path.fullmatch(urlsplit(r.url).path),timeout=225000) as detail:
            with p.expect_response(lambda r:newresponse(r) and urlsplit(r.url).path==API+"workspaces",timeout=220000) as listing:
                sent=w.change("授权新建并交办",prefix+"create")
        record["switchMs"]=round((monotonic()-start)*1000)
        assert w.events==[prefix+"projects",prefix+"prepare",prefix+"create"]
        assert all(sent[k]==v for k,v in prepared.items()) and sent["preview"]==view["preview"]
        assert len(sent["contents"])==55 and all(base64.b64decode(v,validate=True)==(source/f["path"]).read_bytes()
                for f,v in zip(form["files"],sent["contents"]))
        detail=detail.value.json()
        goal=record["goal"]=detail["id"]
        assert detail["text"]==original and listing.value.json()["projectShelf"]["focusGoal"]==goal
        assert not any(s.startswith(API+"personal-intake") for s in w.reads)
        project,=projects()
        assert project.parent.name==view["id"]
        phase=project/"work/goals"/goal
        wait_for(phase/"order-1.json",120)
        record["ticket"]=ticket=read_json(phase/"order-1.json")
        packet=project/"work/private/engineering-requests"/(ticket+".json")
        assert sha(packet.read_bytes())==ticket
        order=read_json(packet)
        assert order["original"]==original and order["round"]==1
        assert order["sources"]==ref["originals"]==inventory(project/"samples")
        assert all(order[role]==read_json(path) for role,path in keys.items())
        assert not any((phase/n).exists() for n in ("meta.json","acceptance.json","trial-1.json"))
        local()
        record["actions"]=["交给受托工程","新建工程","核对授权范围","授权新建并交办"]
        record["sourceSelections"]=3
        record["orderPosts"]=1
        record["executionsConfirmed"]=1
        record["reselected"]=0
        record["orders"]=run(app,"orders","--data",project)
        assert record["orders"]["limit"]==1 and len(record["orders"]["goals"])==1
        assert record["orders"]["goals"][0]["goal"]==goal
        expect(p.get_by_role("dialog",name="详情",exact=True)).to_contain_text(original,timeout=90000)
        shot(p,out/"05-order.png")
    assert inventory(source)==ref["originals"]
    save("sent")

if __name__=="__main__":
    assert __debug__
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
        try:issue(browser)
        finally:browser.close()

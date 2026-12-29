"""Two real documentation edits in one installed desktop. Neither is accepted."""
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import argparse
import json
import os

from playwright.sync_api import expect, sync_playwright

import test_zhan_continued_project as continued
import test_zhan_text_maintenance as previous
from test_zhan_project_kit import downloads, read_json, run, sha, wait_for
from test_zhan_project_switch import BACK, RESTART, SHELF, button, session, shot
from test_zhan_text_lifecycle import TestPage, ledger


@dataclass
class Assignment:
    directory: Path
    files: dict
    grant: dict
    data: Path
    goal: str
    order: str

    @property
    def stage(self):
        return self.data/"work/goals"/self.goal

    def check(self,home):
        assert not (self.stage/"acceptance.json").exists()
        assert [p.name for p in self.stage.parent.iterdir() if p.is_dir()]==[self.goal]
        assert self.order==sha((self.stage/"order-1.json").read_bytes())
        assert ledger(self.data)==dict(development_orders=1,development_returns=0,development_reuse=0)
        assert {k:(self.directory/"original"/k).read_bytes() for k in self.files}==self.files
        index=continued.inspect_index(home,self.grant["id"])
        assert index["phase"]=="returned" and index["orders"]==index["returned"]==1
        report=read_json(self.stage/"verification-report.json")
        assert report["verdict"]=="PASS" and all(report[x] is True for x in
                    ("automaticDeliveryCheck","integrity_passed","task_passed"))
        assert report["verifiedCapsule"]==read_json(self.stage/"meta.json")["capsule"]["integrity"]
        continued.unlocked(self.data)
        return dict(goal=self.goal,orderSha256=self.order,title=self.grant["title"],
                    trial=sha((self.directory/"trial.zip").read_bytes()),quotaSpent=1,
                    userAccepted=False,signatures=5,gitApplyRoundTrip=True,offlineTrial=True)


def start(w,home,out,title,wish,copy):
    directory=home/title
    directory.mkdir()
    out.mkdir()
    source=directory/"original"
    files=copy(source)
    plan=continued.create(w,source,files,title)
    data,=(home/".local/share/zhan").glob("zhan-projects-*/"+plan["id"]+"/project")
    goal=w.issue(wish)
    stage=data/"work/goals"/goal
    wait_for(stage/"order-1.json",90)
    order=sha((stage/"order-1.json").read_bytes())
    assert not (stage/"verification-report.json").exists()
    continued.give_back(w,out)
    print(title,goal,"已交还",flush=True)
    return Assignment(directory,files,plan,data,goal,order)


def second_result(w,app,b):
    p=w.page
    with p.expect_response("**"+SHELF+"/"+b.grant["id"]) as response:
        button(p,b.grant["title"]).click()
    plan=response.value.json()
    assert plan["remaining"]==0 and {**plan,"remaining":1,"preview":b.grant["preview"]}==b.grant
    assert w.change(RESTART,"reopen")==dict(id=plan["id"],preview=plan["preview"])
    w.allow.extend(("trial-copy","archive","proof"))
    downloads(p,b.goal,b.directory,trial_copy=True,trial_label="下载完整试用副本")
    assert w.posts==["launch","trial-copy","archive","proof"]
    previous.verify_offline(app,b.directory,plan,b.directory/"original",b.files,b.goal)


def exercise(app,browser,home,out):
    revision=run(app,"check")["revision"]
    state={}
    started=monotonic()
    with session(app,home,browser,390,state,out,watcher=TestPage) as w:
        sample=continued.SAMPLE
        a=start(w,home,out/"a",sample["title"],sample["wish"],continued.copy_guides)
        assert continued.inspect_index(home,a.grant["id"])["phase"]=="granted"
        assert not (a.stage/"verification-report.json").exists()
        b=start(w,home,out/"b",previous.NAME,previous.GOAL,previous.samples)
        assert a.grant["id"]!=b.grant["id"] and a.goal!=b.goal
        # Persistent members serve both projects. Their separate roles and
        # per-project authorities must survive the desktop switch.
        assert all(a.grant[k]==b.grant[k] for k in ("engineer","reviewer"))
        assert a.grant["engineer"]!=a.grant["reviewer"]
        p=w.page
        two=continued.progress(w,previous.NAME)
        shot(p,out/"02-pair.png")
        for job in (a,b):
            expect(continued.item(p,job.grant["title"])).to_contain_text(
                "有回件，请打开工程核对",timeout=420000)
        elapsed=round(1000*(monotonic()-started))
        shot(p,out/"03-both.png")
        assert not w.failures and w.posts==["launch"]
        phases=[]
        for entry in two:
            items=entry.json()["items"]
            assert {i["id"] for i in items}=={a.grant["id"],b.grant["id"]} and len(items)==2
            assert all(set(i)=={"id","title","orders","returned","phase","revision"} and
                       i["orders"]==1 and i["returned"] in (0,1) for i in items)
            observed={i["title"]:i["phase"] for i in items}
            pair=[observed[j.grant["title"]] for j in (a,b)]
            assert pair.count("working")<=1 and set(pair)<={"working","queued","returned"}
            if not phases or phases[-1]!=pair:
                phases.append(pair)
        print("两单进展",phases,flush=True)
        assert phases[-1]==["returned","returned"]
        assert any("queued" in pair for pair in phases), "本次未观察到第二单排队"
        continued.confirm_result(app,a.directory,w,a.grant,a.data,a.goal,out/"a")
        button(p,"返回工作台").click()
        button(p,"菜单与对话").click()
        button(p,"返回个人空间").click()
        assert set(w.change(BACK,"return"))=={"session"}
        continued.progress(w,previous.NAME)
        second_result(w,app,b)
        assert not w.failures
    assert state["exit"]==0
    result=dict(revision=revision,session=state,chromium=browser.version,
                liveDispatch=False,elapsedMsToBoth=elapsed,phases=phases,
                cases=[j.check(home) for j in (a,b)])
    assert result["cases"][0]["trial"]!=result["cases"][1]["trial"]
    (out/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print("PASS 两工程各一单，分开核对原件、额度、独审、交付、复原及回退。均未签收。",flush=True)


if __name__=="__main__":
    os.umask(0o077)
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--app",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args=cli.parse_args()
    args.output.mkdir()
    with TemporaryDirectory(prefix="zhan-pair-",dir="/tmp") as home,sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path="/usr/bin/chromium",args=["--disable-background-networking"])
        try:
            exercise(args.app.resolve(),browser,Path(home),args.output)
        finally:
            browser.close()

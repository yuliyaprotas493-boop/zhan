"""Eligibility and immutability checks before creating a first order. Own throwaway fixtures."""
from pathlib import Path
import sys,os,json,secrets,tempfile
from contextlib import redirect_stderr
from unittest.mock import patch

assert len(sys.argv)==3
sys.path.insert(0,str(Path(__file__).resolve().parent))
from check_orders import (app,seal,base,NS,ws,cc,project_server,browser_launch,no_browser,body,
    tp,sample,originals,expected,project_shelf,_publish,Refusal)
from stage_e import engineering,work_order

def run():
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        home=Path(tmp)
        profile=home/"private"
        os.environ["GENAI_SPANS_DB"]=str(home/"spans.sqlite3")
        args=NS(data=profile,source=None,engineer=None,reviewer=None,orders=None,port=0,
                browser=False,link=False,from_personal=None)
        desktop=ws.Desktop(profile)
        passed={}
        def handle(host,root,port,*,open_browser,link,desktop):
            if not (root/".owner").exists():
                _publish(root/".owner",secrets.token_urlsafe(32))
            desktop.mark_started()
            server=NS(stage_e_project_host=host,server_port=21000,stage_e_hub=NS(publish=lambda _:None))
            with desktop.active(server,host,False,False):
                cur=server.desktop_turn
                assert cur.personal and not tp.location(profile).exists()
                book=host.deliberations
                def note(label,text=sample["wish"],**kw):
                    n=book.record("",dict(requestId=label,text=text,**kw))
                    return dict(session=cur.session,topicId=n["id"],revision=n["revision"])
                def post(route,payload): return cur.handle(ws.ROUTE+"/"+route,payload)
                def deny(label,fn):
                    try: fn()
                    except (Refusal,ValueError,OSError) as ex:
                        passed[label]=type(ex).__name__
                    else: raise AssertionError(label)
                    assert not cur.shelf.root.exists() and not cur.continuations.journal.exists()
                def prepare(intent): return post("commissions/prepare",intent)
                def create(intent): return cur._prepare("commissions/create",intent)
                def programs(): return post("programs",dict(session=cur.session))
                discuss=note("discussion","帮我修一下说明书吧")
                first=note("sample")
                assert post("commissions/projects",first)==dict(items=[],blocked=0)
                deny("discussion",lambda:post("commissions/projects",discuss))
                for reason,entry in (("hidden",note("hide",hidePreview=True)),
                               ("same-words",note("same","把「甲」改为「甲」")),
                               ("additional-requirement",note("more",sample["wish"]+"再改成白色"))):
                    deny(reason,lambda:post("commissions/projects",entry))
                assert not tp.location(profile).exists() and not (profile/tp.PIN).exists()
                native=tp.Launcher.invoke
                enrolled={}
                def cut_second(engine,role,operation,**kw):
                    assert operation=="enroll"
                    outcome=native(engine,role,operation,**kw)
                    assert outcome=="ready"
                    public=home/kw["slot"]/"pair"/role/"public.json"
                    enrolled[role]=json.loads(public.read_bytes())
                    if len(enrolled)==2:
                        raise OSError("synthetic interruption before publication of the pair")
                    return outcome
                with patch.object(tp.Launcher,"invoke",cut_second):
                    deny("enroll-interrupted",programs)
                assert len(enrolled)==2 and not tp.location(profile).exists() and not (profile/tp.PIN).exists()
                people=programs()
                assert people==tp.binding(profile,desktop.owner)
                work_order.separate(**enrolled)
                assert all(enrolled[k]["public_key"]!=people[k]["public_key"] for k in people)
                assert people["engineer"]["public_key"]!=people["reviewer"]["public_key"]
                assert not cur.shelf.root.exists()
                assert cur.shelf.programs==people
                parts,contents=body(originals)
                form=dict(title="公开说明书",orders=2,files=parts,**people)
                intent=dict(first,form=form,contents=contents)
                preview=prepare(intent)
                assert preview["textPlan"]==expected and preview["creating"] is True
                assert "receivePreview" not in preview and prepare(intent)==preview
                assert not cur.shelf.root.exists() and not cur.continuations.journal.exists()
                consent=dict(intent,preview=preview["project"]["preview"])
                for which in ("engineer","reviewer","both"):
                    prior=enrolled if which=="both" else dict(people,**{which:enrolled[which]})
                    work_order.separate(**prior)
                    deny("other-local-"+which+"-preview",lambda:prepare(dict(intent,form=dict(form,**prior))))
                    deny("other-local-"+which+"-confirm",lambda:create(dict(consent,form=dict(form,**prior))))
                other=note("clone")
                alt={r:engineering.create(home/r,r,"audit-"+r,r+"-fixture") for r in ("engineer","reviewer")}
                remote=dict(form,**alt)
                engineering_intent=dict(first,form=remote)
                eng=post(cc.ENGINEERING+"prepare",engineering_intent)
                assert "receivePreview" in eng and "textPlan" not in eng
                plain=post("preview",dict(form=form))
                deny("ordinary-preview",lambda:create(dict(consent,preview=plain["preview"])))
                deny("ordinary-use-text-preview",lambda:cur._prepare("create",dict(form=form,
                    preview=consent["preview"],contents=contents)))
                deny("engineering-on-text",lambda:create(dict(consent,preview=eng["project"]["preview"])))
                deny("text-on-engineering",lambda:cur._prepare(cc.ENGINEERING+"create",
                    dict(consent,form=remote)))
                deny("text-roles-on-engineering",lambda:cur._prepare(cc.ENGINEERING+"create",consent))
                deny("engineering-roles",lambda:prepare(dict(intent,form=remote)))
                deny("topic",lambda:create(dict(consent,**other)))
                deny("session",lambda:create(dict(consent,session=secrets.token_hex(16))))
                deny("session-changed",lambda:post("programs",dict(session=secrets.token_hex(16))))
                deny("discussion-as-source",lambda:prepare(dict(intent,**discuss)))
                for key,value in (("text",sample["wish"]),("liveDispatch",False),("receive",True),
                                  ("approved",True),("review",{}),("goalId","unused")):
                    deny("foreign-"+key,lambda:create(dict(consent,**{key:value})))
                deny("preview-at-prepare",lambda:prepare(consent))
                deny("no-preview",lambda:create(intent))
                deny("preview-without-bytes",lambda:prepare(dict(first,form=form)))
                deny("wrong-content",lambda:create(dict(consent,contents=list(reversed(contents)))))
                deny("missing-content",lambda:prepare(dict(intent,contents=contents[:1])))
                deny("wrong-size",lambda:prepare(dict(intent,form=dict(form,files=[
                    dict(parts[0],size=parts[0]["size"]+1),parts[1]]))))
                for label,changes in (("title",dict(title="另一版")),("quota",dict(orders=1)),
                    ("swap",dict(engineer=people["reviewer"],reviewer=people["engineer"])),
                    ("different-reviewer",dict(reviewer=alt["reviewer"])),
                    ("different-editor",dict(engineer=alt["engineer"])),
                    ("different-pair",alt)):
                    deny(label,lambda:create(dict(consent,form=dict(form,**changes))))
                def equally_long(k):
                    old=originals[k]
                    assert old.endswith(b"\n")
                    return {**originals,k:old[:-1]+b" "}
                for label,files in (("same-hits-edited",equally_long("README.md")),
                    ("same-hits-untouched",equally_long("maintenance/README.md")),
                    ("reordered",dict(reversed(list(originals.items())))),
                    ("renamed",{"README.md":originals["README.md"],"b.md":originals["maintenance/README.md"]}),
                    ("dropped",{"README.md":originals["README.md"]})):
                    new_parts,new_contents=body(files)
                    changed=dict(intent,form=dict(form,files=new_parts),contents=new_contents)
                    again=prepare(changed)
                    assert again["textPlan"]==expected and again["project"]["preview"]!=consent["preview"]
                    deny(label,lambda:create(dict(changed,preview=consent["preview"])))
                word=sample["before"].encode()
                for label,files in (("unsupported",{"a.py":word}),
                    ("no-matches",{"readme.txt":b"nothing here"}),
                    ("non-utf8",{"readme.txt":word+b"\xff"}),
                    ("too-many-files-to-edit",{str(i)+".md":word for i in range(5)}),
                    ("too-many-matches",{"readme.md":word*4097}),
                    ("json-key",{"a.json":b'{"'+word+b'":"x"}'}),
                    ("malformed-json",{"a.json":b'["'+word+b'"'})):
                    new_parts,new_contents=body(files)
                    changed=dict(intent,form=dict(form,files=new_parts),contents=new_contents)
                    deny(label,lambda:prepare(changed))
                json_value={"a.json":b'{"a":"'+word+b'"}'}
                new_parts,new_contents=body(json_value)
                assert prepare(dict(intent,form=dict(form,files=new_parts),contents=new_contents))[
                    "textPlan"]["matches"]=={"a.json":1}
                for label,marker in (("edit-stopped",tp.location(profile)/"engineer/STOP"),
                    ("review-stopped",tp.location(profile)/"reviewer/STOP"),
                    ("discussion-revoked",profile/"desk/DELIBERATIONS_REVOKED")):
                    marker.touch(exist_ok=False)
                    try: deny(label,lambda:create(consent))
                    finally: marker.unlink()
                with patch.object(type(seal),"intact",return_value=False):
                    deny("installation-unavailable",lambda:create(consent))
                with patch.object(project_shelf,"_publish_rename",side_effect=OSError("synthetic publish interruption")) as fake:
                    deny("publication-interrupted",lambda:create(consent))
                    assert fake.call_count==1
                for change,extra in (("pause",{}),("withdraw",{}),("visibility",dict(hidePreview=True)),
                                     ("revise",dict(text=sample["wish"].replace("把","将",1)))):
                    item=note(change)
                    attempt=dict(intent,**item)
                    proposal=prepare(attempt)
                    view=proposal["project"]["preview"]
                    updated=book.record(item["topicId"],dict(kind=change,requestId="do-"+change,
                        expectedRevision=item["revision"],**extra))
                    if change=="revise":
                        revised=prepare(dict(attempt,revision=updated["revision"]))
                        assert revised["textPlan"]==expected and revised["project"]["preview"]!=view
                    deny(change,lambda:create(dict(attempt,preview=view)))
                    deny(change+"-advanced",lambda:create(dict(attempt,revision=updated["revision"],preview=view)))
                save=cur.shelf._save
                latest=[]
                def intervene(owner,view,copies,*,before_publish=None):
                    def cut():
                        latest.append(book.record(first["topicId"],dict(kind="pause",requestId="pause-late",
                            expectedRevision=first["revision"])))
                        before_publish()
                    return save(owner,view,copies,before_publish=cut)
                with patch.object(cur.shelf,"_save",intervene):
                    deny("late-pause",lambda:create(consent))
                assert len(latest)==1 and latest[0]["status"]!="open"
                assert not list(home.glob("zhan-stage-*"))
                assert not list(home.glob("zhan-enroll-*"))
                assert not cur.shelf.root.exists() and not cur.continuations.journal.exists()
                assert tp.binding(profile,desktop.owner)==people
                assert not list(home.rglob("order-1.json")) and not list(home.rglob("acceptance.json"))
        with patch.object(project_server,"serve_workspace",handle),patch.object(browser_launch,"launch_browser",no_browser), \
             open(os.devnull,"w") as sink,redirect_stderr(sink):
            desktop.run(args,seal,app["serve"])
        assert passed.get("late-pause") and seal.intact(full=True)
        print(json.dumps(dict(denied=passed,count=len(passed),published_projects=0,registrations=2,orders=0,
             allowed=["pair-enrollment-retry","identical-preview","changed-new-preview","ordinary-preview",
                      "engineering-preview","json-value"]),sort_keys=True),flush=True)

if __name__=="__main__": run()

"""Recount from exact controls, network observations and actual CLI output."""
from pathlib import Path
from hashlib import sha256
import json,sys,re
HERE=Path(__file__).resolve().parent
def digest(raw):
    return sha256(raw).hexdigest()
def load(filename):
    file=HERE/filename
    if not file.exists():
        file,=HERE.glob("????????/"+filename)
    return json.loads(file.read_bytes())
assert not sys.flags.optimize
freeze=digest((HERE/"frozen.json").read_bytes())
assert freeze=="e5aa008d9c7fa7b5dbd27fb9431173d96b99e2fa4ae348fc53ec8c454c5ac7b2"
spec=load("frozen.json")
current=spec["markers"]["current"]
assets={name:digest(body.encode()) for name,body in spec["files"].items()}
old={"existing":["工程项目",spec["title"],"确认打开工程"],"new":["工程项目","新建工程","核对授权范围","授权并新建工程"]}
def recount(name):
    r=load(name)
    assert r["criteria"]==freeze and r["passed"]
    if "/" in name: assert name.split("/")[0]==r["revision"][:8]
    assert r["assets"]==assets
    package,=[x for x in load("packages.log") if x["revision"]==r["revision"]]
    assert package["verifiedFiles"]==259 and package["archive"]==r["sha256"] and package["manifest"]==r["manifest"]
    assert r["program"]=={k:digest((HERE/k).read_bytes()) for k in ("exercise.py","direct.py","run.py")}
    assert all(digest((HERE/name).with_name(img).read_bytes())==sha for img,sha in r.get("images",{}).items())
    final="f2b2b03e5c0493195a7198929e069bdb9d0665dd"
    if r["revision"]!=spec["baseline"]:
        assert r["revision"]==final and r["sha256"]=="c9358718e4f95fa5904f84568500c247a352c3b091d1eea3ba49f73c9f312396"
        assert "交给受托工程" in r["detailButtons"]
        prefix="project-shelf/commissions/engineering/"
        endpoint=prefix+("create" if r["mode"]=="new" else "open")
        commits=[row[3] for row in r["network"] if row[1:3]==["response",endpoint]]
        attempts=sum(row[1:3]==["POST",endpoint] for row in r["network"])
        assert len(commits)==attempts
        if r["scenario"]=="stale":
            assert commits==([] if r.get("previewWithdrawn") else [409])
        else:
            assert commits==[200]
        assert not any(row[2].startswith("personal-intake") for row in r["network"])
    else:
        assert r["sha256"]==spec["sha256"] and "交给受托工程" not in r.get("detailButtons",[])
    mode,scenario=r["mode"],r["scenario"]
    assert r["width"]==(1280 if mode=="existing" else 390)
    assert len(r["sessions"])==(3 if scenario=="interrupted" else 2)
    assert all(s["exit"]==0 and s["liveDispatch"] is False for s in r["sessions"])
    for image in r.get("images",{}):
        raw=(HERE/name).with_name(image).read_bytes()
        assert raw[:8]==b"\x89PNG\r\n\x1a\n" and int.from_bytes(raw[16:20],"big")==r["width"] and int.from_bytes(raw[20:24],"big")==844
    assert not any(endpoint.endswith("/continue") for _,_,endpoint,*other in r["network"])
    assert r["grants"]==0
    summary=[name,mode]
    if scenario=="drop_control":
        assert r["doubleClick"] and r["navigationInterrupted"] and r["coldOneEmptyProject"]
        assert r["empty"]["restart"]==dict(goals=[],limit=2)
        return summary+["双击与切换断线控制有效"]
    assert r["saved"]==dict(revised=True,discussion=True,other=True)
    if scenario=="controls":
        assert r["sideEffectFree"] and r["secondTabSavedRevision"] and r["editPersisted"] and len(r["identityRefusals"])==2
        return summary+["双标签改稿、缺失与重复身份控制有效"]
    if scenario=="stale":
        assert r["secondTabSavedRevision"] and r["staleNoDispatch"] and r["staleNoDispatchAfterRestart"]
        assert r.get("previewWithdrawn") or 400<=r["staleStatus"]<500
        if mode=="existing":
            assert r["empty"]["restart"]==dict(limit=2,goals=[])
        return summary+["旧预览撤下，未发单" if r.get("previewWithdrawn") else "确认被拒，未发单"]
    assert r["commissioned"] and not r["localText"] and not r["calls"] and r["liveDispatch"] is False
    assert not r["ownerAccepted"] and not r["independentReview"] and not r["otherMarkersFound"] and r["sourcesIntact"]
    assert r["balanceAtRestart"]==1 and r["stableAfterRestart"]
    check=r["checkout"]
    assert check["goal"]==r["goal"] and check["order"]==r["order"] and check["original"]==current
    assert check["assets"]==assets and check["files"]==3 and check["round"]==1 and check["previous"] is None
    assert check["reviewerChecked"] and not check["otherMarkersFound"]
    orders=r["orders"]
    assert len(orders)>=3 and all(o==dict(limit=2,goals=[dict(goal=r["goal"],stage="等待工程作者 · 第 1 轮")]) for o in orders)
    if r["revision"] in (spec["baseline"],final):
        assert r["confirmedAuthorAndReviewer"]
        assert len(r["ledgers"])==len(orders) and all(counts==dict(development_orders=1,development_returns=0,development_reuse=0) for counts in r["ledgers"])
    if scenario=="interrupted":
        assert r["doubleClick"] and r["navigationInterrupted"] and r["reopenedOriginalFromNote"]
        assert r["sameOrderAfterEdit"] and r["changedAfterDispatch"] and len(orders)==4
        assert len([a for a in r["actions"]["doubleAndDisconnect"] if a[0]=="double"])==1
        assert [a[1] for a in r["actions"]["restart"]][-2:]==["核对原工程","打开原单"]
        assert not any(e[2]=="launch" for e in r["network"] if e[0]=="doubleAndDisconnect")
        return summary+["双击、切换断线、重启、再改原话仍一单"]
    actions=r["actions"]["dispatch"]
    clicks=[label for kind,label in actions if kind in ("click","confirm")]
    fields=[label for kind,label in actions if kind in ("fill","public","directory")]
    network=[entry[1:] for entry in r["network"] if entry[0]=="dispatch"]
    confirms=[x for x in clicks if x in {"确认打开工程","授权并新建工程","交办这句话","授权新建并交办","打开并交办"}]
    assert confirms==[label for kind,label in actions if kind=="confirm"]
    assert fields==(["项目名称","工单上限","选择源码目录","工程作者公开身份","独审员公开身份"] if mode=="new" else [])
    assert r["visibleTask"] and r["previewNoContents"] and r["suppliedExactSources"]
    assert r["defaultLimit"]==1 and r["balanceAtDispatch"]==2
    if scenario=="baseline":
        assert r["revision"]==spec["baseline"] and r["sha256"]==spec["sha256"]
        assert r["pickerChoices"]==2 and clicks==old[mode]+["从个人空间选择",current,"交办这句话"]
        assert len(confirms)==2 and r["empty"]["dispatch"]==dict(limit=2,goals=[])
        assert ["GET","personal-intake"] in network and ["response","personal-intake/selected",200] in network
    else:
        assert scenario=="candidate" and r["revision"]!=spec["baseline"]
        assert r["cancelNoEffect"] and r["hashesVisible"] and r["focusGoal"]==r["goal"]
        assert clicks==spec["direct"][mode] and len(confirms)==1
        assert not any(entry[1].startswith("personal-intake") for entry in network)
        operations=["projects","prepare","create"] if mode=="new" else ["projects","preview","open"]
        expected=["project-shelf/commissions/engineering/"+op for op in operations]+["launch"]
        assert [e[1] for e in network if e[0]=="POST"]==expected
        assert [e[1] for e in network if e[0]=="response" and e[2]==200]==expected
        selection={"revision","topicId","session"}
        payload=selection|({"form"} if mode=="new" else {"id"})
        assert [set(keys) for keys in r["fields"]["dispatch"]]==[selection,payload]
        assert set(r["fields"]["dispatchSubmission"])==payload|({"contents","preview"} if mode=="new" else {"preview"})
        text=r["panelAtDispatch"]
        assert current in text and all(path in text for path in assets) and "外部费用未知" in text
        assert all(key in text for key in ("fixture-engineer","fixture-reviewer","工单上限 2 张","原件不变"))
        assert all(key in r["selector"] for key in (current,"公开身份","工程作者","独审员","源码副本","新建工程"))
        if mode=="existing":
            assert spec["title"] in r["selector"] and "剩余 2 张工单" in r["selector"]
        else:
            assert "还没有可选的受托工程" in r["selector"]
        assert not any(key in r["selector"] for key in assets)
        assert not any(key in r["selector"] or key in text for key in ("旧稿松针甲","旁项烛光乙","讨论露珠丙","改稿云雀丁"))
        assert "占用 1 张" in text and "剩余 1 张" in text
        assert "返回个人空间" in text and "签收" in text and "调用模型" in text
        if mode=="new":
            assert [kind for kind,_ in r["identityRefusals"]]==["missing-reviewer","author-as-reviewer"]
            assert "独审员" in r["identityRefusals"][0][1] and "不同" in r["identityRefusals"][1][1]
    counts=dict(clicks=len(clicks),confirmations=len(confirms),reselected=clicks.count(current),fields=len(fields))
    assert counts==r["counts"]["dispatch"]
    return summary+[dict(counts,navigation=counts["clicks"]-counts["confirmations"],textFields=sum(k=="fill" for k,_ in actions),fileChoices=sum(k in ("public","directory") for k,_ in actions))]
for name in sys.argv[1:] or sorted(p.relative_to(HERE).as_posix() for p in HERE.glob("????????/*.json")):
    assert re.fullmatch("(?:[a-f0-9]{8}/)?[0-9a-z-]+[.]json",name)
    print(json.dumps(recount(name),ensure_ascii=False))

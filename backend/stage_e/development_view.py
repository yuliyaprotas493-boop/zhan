"""Owner projection of a development mandate. Never dispatch from a list or a detail read."""
import json
import re

from batch2_protocol import Refusal, digest
from .orchestrator import read_json
from .proposal_trace import check_call, key_for, responsible
from .batch2_dispatch import call
from . import work_order


def _review_usage(manager,signed,attempt):
    """Read only the summary of the evidence already verified by checked_trial."""
    from .change_proof import EVIDENCE_LIMIT
    from .project_sources import read_source
    source=dict(path=signed["request"]+".evidence",sha256=signed["evidence"])
    raw=read_source(manager.host.root/"trial-requests",source,EVIDENCE_LIMIT)
    from verification.review_context import usage
    return usage(json.loads(raw)["modelReview"],attempt)


def _notice(manager,mandate,entry,trial):
    """Verify the exact trial before showing a non-decision or a material receipt."""
    from .project_sources import read_source
    from verification.review_context import pending_review
    from verification.review_sources import checksum,encode
    _,packet=manager.queue._build(mandate,entry)
    raw=encode(packet)
    folder=manager.host.root/"trial-requests"
    if checksum(raw)!=trial or read_source(folder,dict(path=trial+".json",sha256=trial),len(raw))!=raw:
        raise Refusal("CHANGED_TRIAL_REVIEW")
    reviewer=manager.host.trusted_reviewer
    if reviewer["family"].casefold()==work_order.LOCAL_REVIEW:
        held,assigned,joint=pending_review(folder,raw,reviewer)
        if held or assigned:
            return held,assigned,joint,False
    return None,False,False,work_order.received(folder,mandate,entry["round"],trial,reviewer)


def list_early(manager,rows):
    manager.check()
    known = {r["id"] for r in rows}
    for path in manager.wb.root.glob("g-*/mandate.json"):
        gid = path.parent.name
        if gid in known or (path.parent/"meta.json").exists():
            continue
        view = show(manager,gid)
        rows.append(dict(id=gid, title=view["text"][:80], status=view["status"],
                         statusLabel=view["statusLabel"], shape="development"))
    manager.check()
    sources = len(manager.base["inventory"])
    details = dict(sources=sources,files=min(sources,manager.config["files"]),
                   calls=manager.config["calls"], model=manager.model)
    if getattr(manager,"commissioned",False):
        details.update(commissioned=True, orders=manager.config["orders"])
        if getattr(manager,"local_text",False):
            details["localText"]=True
        from .owner_return import annotate
        annotate(manager,rows)
    return details


def _early(gid,text,paused):
    return dict(id=gid, goalId=gid, text=text, shape="development", status="paused" if paused else "running",
                statusLabel="已暂停" if paused else "已接单", planner="local-author", generation=1, paused=paused,
                kernel=dict(structureDigest="", stateDigest="", waves=[], waveCount=0, units=[], unitCount=0, doneCount=0),
                organization=dict(stations=[],stationCount=0,board=[],relations=[]),
                runtime=dict(receipts=[], receiptCount=0, maxPeakTreeRssKb=0, sandboxes=""),
                decisions=[], unknownUnits=[], continuity=dict(handoffCount=0,sessions=[],sessionCount=0),
                projectOrder=True, projectDelivery=dict(verified=False, accepted=False, rehearsal=False, automatic=True),
                log=[], task_passed=False, integrity_passed=False)


def calls(manager, mandate, *, interim=None):
    gid = mandate["goal"]
    root = manager.wb.gdir(gid)
    result = []
    for path in sorted(root.glob("proposal-*-*/bound.json")):
        unit = path.parent.name
        if not re.fullmatch("proposal-[12]-[1-4]", unit) or path.is_symlink() or path.parent.is_symlink():
            raise Refusal("UNBOUND_PROPOSAL")
        key = key_for(manager, gid, unit)
        binding = read_json(path)
        if binding["key"] != key:
            raise Refusal("UNBOUND_PROPOSAL")
        ctx = manager.host.resolve(binding["context"])
        role = responsible(json.loads(ctx["text"]))
        base = dict(unit=unit, role=role, member=mandate["team"][role]["holder"])
        if not (path.parent/"settled.json").exists():
            order = manager.host.resolve(binding["order"])
            assignment = manager.host.resolve(order["assignment_ref"])
            row = manager.registry.get_assignment(assignment["assignment_id"])
            if (order["key"] != key or order["member_id"] != base["member"]
                    or order["clause_refs"] != [digest(mandate)]
                    or any(assignment.get(k) != v for k, v in key.items())
                    or assignment["runtime_id"] != key["invocation_id"] or assignment["model_id"] != manager.model
                    or row["authority_ref"] != digest(mandate) or row["member_id"] != base["member"]
                    or row["project_id"] != key["project_id"] or row["unit_ref"] != unit or row["goal_ref"] != gid):
                raise Refusal("UNBOUND_PROPOSAL")
            state = call(manager.host.ports, key, "B", "lookup")["state"]
            result.append(dict(**base, settled=False, status=state))
            continue
        actual, evidence = check_call(manager, mandate, key)
        if interim is not None and actual["status"] == "succeeded":
            from .offline_inference import decode
            answer = decode(actual["raw"])
            part = interim.setdefault(int(unit.split("-")[1]), {})
            if role == "decision":
                aim = answer.get("understanding", answer.get("aim"))
                if type(aim) is str and 1 <= len(aim.strip()) <= 256:
                    part["understanding"] = aim
            if role == "architecture":
                items = answer.get("acceptance")
                if (type(items) is list and 0 < len(items) <= 3
                        and all(type(item) is str and 0 < len(item.strip()) <= 240 for item in items)):
                    part["acceptance"] = items
        result.append(dict(**base, settled=True, fact=evidence["fact"], durationMs=actual["elapsedMs"],
                           status=actual["status"], tokens=actual["counts"]["total"]))
    return result


def show(manager,gid):
    m = manager.mandate(gid)
    d = manager.wb.gdir(gid)
    ready = (d/"meta.json").is_file()
    paused = (d/"development-paused").exists()
    v = manager.wb.view(gid) if ready else _early(gid,m["body"]["text"],paused)
    if not ready:
        v["projectDelivery"]["rehearsal"] = manager.host.rehearsal
    interim = {}
    history = calls(manager,m,interim=interim)
    n = 2 if (d/"requested-2.json").exists() else 1
    phase = "queued"
    text = "已接单，准备核对人员、预算和项目副本。"
    if (d/f"requested-{n}.json").is_file():
        phase = "preparing"
        text = "正在核对本机可用的项目材料。"
        if getattr(manager,"commissioned",False):
            text = ("已向受托工程作者发出工单，等待签署的修改。"
                    if (d/f"order-{n}.json").is_file() else "正在核对授权版本和工程委托。")
        if history and history[-1]["unit"].startswith(f"proposal-{n}-") and not history[-1]["settled"]:
            role = history[-1]["role"]
            text = {"decision":"个人决策大脑正在核对你的原话和项目现有功能。",
                    "architecture":"总架构师正在定位改动范围。",
                    "engineering":"首席工程师正在本机拟定修改。"}[role]
    proposal = read_json(d/f"proposal-{n}.json")
    contents = interim.get(n,{})
    if proposal:
        entry = manager.host.resolve(proposal)
        if digest(["proposal",entry]) != proposal or entry["mandate"] != digest(m):
            raise Refusal("CHANGED_PROPOSAL")
        details = entry["result"]
        if details.get("comparison"):
            from .reuse_step import used
            if used(manager,m,details["comparison"]):
                contents["recalled"] = True
        contents.update({k:details[k] for k in ("understanding","rationale","acceptance")})
        if details.get("preflight") in ("unavailable","clean"):
            contents["preflight"] = details["preflight"]
        contents["paths"] = sorted({e["path"] for e in details["edits"]})
    issue = None
    if (d/f"trial-{n}.json").is_file():
        issue = manager.queue.review_issue(gid, read_json(d/f"trial-{n}.json"))
        phase = "trial"
        text = {
            "receiving":"正在接收独审回件。修改已保存，待收齐后自动核对。",
            "missing":"已收到独审结论，正在等原始验证记录。收齐后自动继续，无需重新提交。",
            "mismatch":"验证记录与独审签名不符，已暂停交付。需由原审查人核对并提供签署时的原件。",
            "invalid":"独审材料不完整或与本次修改不符。需由原审查人核对验证方法、日志和结论。"
        }.get(issue,"已提交功能验证请求，等待独立审查结果。原项目保持不变。")
    reviews = []
    held=None
    assigned=False
    received=False
    commissioned=getattr(manager,"commissioned",False)
    if commissioned:
        reviewer=manager.host.trusted_reviewer
        contents.update(commissioned=True,engineerId=manager.config["engineer"]["member"],
                        reviewerId=reviewer["member"])
        if reviewer["family"].casefold()==work_order.LOCAL_REVIEW:
            contents["reviewEngine"]=work_order.LOCAL_REVIEW
    for attempt in range(1,n+1):
        verdict = read_json(d/f"decision-{attempt}.json")
        if verdict is not None:
            # A signature alone is not enough. The private request, its round,
            # the original files and v2 evidence must still agree.
            signed, _ = manager.queue.checked_trial(m, attempt)
            if signed["decision"] != "revise" and attempt < n:
                raise Refusal("CHANGED_TRIAL_REVIEW")
            reviews.append(dict(attempt=attempt, decision=signed["decision"], reason=signed["reason"]))
            if contents.get("reviewEngine")==work_order.LOCAL_REVIEW:
                contents.setdefault("reviewUsage",[]).append(_review_usage(manager,signed,attempt))
            if signed["decision"] == "revise":
                contents.update(feedback=signed["reason"])
                if n==1:
                    phase,text = "revision","独审退回，准备按原目标修正。"
            else:
                contents.update(review=signed["reason"])
        elif attempt < n:
            raise Refusal("CHANGED_TRIAL_REVIEW")
        elif phase=="trial" and not issue and commissioned and not getattr(manager,"local_text",False):
            from verification.review_context import usage,UNRESOLVED
            from verification import review_meter
            trial=read_json(d/f"trial-{n}.json")
            if manager.queue.has_review_notice(trial):
                try:
                    held,assigned,joint,received=_notice(manager,m,entry,trial)
                except (KeyError,ValueError,TypeError,AttributeError,Refusal,OSError,RecursionError):
                    issue="invalid"
                    text="独审记录未能复核，已暂停交付。请由原审查人核对记录。"
                if received:
                    text="独审方已用独立原件复原本版。等待实测和审查结论，尚未通过或交付。"
                elif held and held.get("protocol")==UNRESOLVED:
                    contents["unresolvedReview"]=dict(attempt=n)
                    text=("独审结果未知。原独审方已确认本次审阅中断，未取得原始答复。"
                          "结论与实际用量未知。工单额度仍占用，系统不会重复派发或交付。")
                elif held and held.get("protocol")==review_meter.PROTOCOL:
                    contents["nonconformingReview"]=dict(attempt=n)
                    contents.setdefault("reviewUsage",[]).append(review_meter.usage(held,n))
                    text=("独审答复超出字数限制，无法作出结论。已核对实际用量。"
                          "项目未改动，系统不会重复派发或交付。")
                elif held:
                    contents["insufficientReview"]=dict(attempt=n,contextReview=joint)
                    contents.setdefault("reviewUsage",[]).append(usage(held,n))
                    text=("独审已收齐回执，证据不足，未通过。"
                          + ("分片未能确定整体效果，需由原独审方联合核对完整改动。" if joint else
                             "需要核对未排除的疑点，系统不会重复派发。")
                          + "原项目保持不变。")
                if assigned and "nonconformingReview" in contents:
                    contents["nonconformingReview"]["pending"]=True
                    text="原独审方已接收新增实测和源码。仅首审用量已核实，补证审阅尚无有效结论。系统不会重复派发。"
                elif assigned:
                    title="独审方已接收整包复核" if held else "独审方已接收本版"
                    text=title+"，尚未收齐审阅回执。若审阅中断，请原独审方核对本次记录。不会重复派发或提前交付。"
    if reviews:
        contents["roundReviews"] = reviews
    stop = read_json(d/"development-stop.json")
    if ready:
        phase,text = "changing","功能预检已通过，正在隔离副本内生成改动。"
        if v["status"]=="awaiting_review":
            phase,text = "review","已写入隔离副本，等待核对实际文件和执行证据。"
        if v["projectDelivery"]["verified"]:
            phase,text = "delivery","交付已核验，可查看修改与回退文件。"
            if commissioned:
                contents["trialSourceCount"]=len(manager.base["inventory"])
        elif v["status"]=="completed":
            phase,text = "verification","正在核对最终版本和结算。"
    if not ready and not paused and not manager.current(m):
        stop = dict(reason="authority")
    if stop or v["status"] in ("blocked","needs_reconcile","rejected"):
        phase = "blocked"
        reason = (stop or {}).get("reason")
        text = {"proposal":"未能生成可核对的修改。原项目没有改变。",
                "unchanged":"返工后操作效果仍与退回版相同。没有再送审或交付，原项目保持不变。",
                "budget":"本项目的本机调用额度已用完，没有继续派工。",
                "authority":"原任期已暂停或结束，任务已停止派工。恢复原任期可以继续，换任后需重新交办。",
                "unknown":"本机调用的结果需要核对，系统不会再次发送。",
                "rejected":"第二版仍未通过独审，已停止自动返工。",
                "interrupted":"处理被中断，须核对现场，不会重复发出结果不明的调用。"
                }.get(reason,"执行条件或证据有变，已停止，等待核对。")
        v.update(status="blocked",statusLabel="需要核对")
        if ready and not stop:
            from . import admission_refusal
            if v.get("verdictLabel")==admission_refusal.MESSAGE:
                v["statusLabel"] = admission_refusal.LABEL
                text = admission_refusal.MESSAGE
    elif v["paused"]:
        phase,text = "paused",("已暂停派工，正在执行的本机调用会完成核账。"
                               if any(not row["settled"] for row in history) else "已暂停派工。")
    elif not ready:
        if (phase == "preparing" and not proposal and manager.queue.active == gid
                and getattr(manager.queue, "compute_wait", None) == (gid, n)
                and all(row["settled"] for row in history)):
            v["statusLabel"] = "等待本机算力"
            text = "正在排队等待本机算力，尚未发出新的调用。空闲后会自动继续。"
        elif assigned and "nonconformingReview" in contents:
            v["statusLabel"]="等待补证审阅回执"
        elif assigned:
            v["statusLabel"]="等待整包复核回执" if held else "等待独审回执"
        elif "unresolvedReview" in contents:
            v["statusLabel"]="独审结果未知"
        elif held:
            v["statusLabel"]="独审答复超长" if "nonconformingReview" in contents else "独审证据不足"
        elif phase == "trial" and issue:
            v["statusLabel"] = {"receiving":"接收独审回件","missing":"等待独审材料"}.get(issue,"独审材料需核对")
        elif phase=="trial" and received:
            v["statusLabel"]="独审方已接件，等待实测"
        elif phase=="preparing" and commissioned and (d/f"order-{n}.json").is_file():
            v["statusLabel"]="等待工程回件"
        else:
            v["statusLabel"] = {"trial":"等待独审结果","preparing":"正在准备修改","revision":"已退回修改"}.get(phase,"已接单")
    if getattr(manager,"local_text",False):
        local=getattr(manager.wb,"text_service",None)
        if not paused and phase not in ("blocked","delivery","verification") and not v.get("paused"):
            if local is None or gid in local.holds:
                text="本机程序已停止自动尝试。请核对本机身份和原件，从个人空间重开原工程。无需重复交办。"
                v["statusLabel"]="需核对运行条件"
            elif phase=="preparing":
                text="本机 Rust 文字程序正在按原话修订副本。原件保持不变。"
                v["statusLabel"]="本机文字修订"
            elif phase=="trial" and not issue:
                text="独立程序正在从原话和另一份开项原件逐字复核整份副本。"
                v["statusLabel"]="独立程序复核中"
            elif phase=="changing":
                text="逐字复核已通过，正在写入隔离副本。"
            elif phase=="review":
                text="复核程序正在核对实际写入的文件、人员任期和执行回执。"
    if history:
        from .roster import public_ids
        public = public_ids(manager.registry)
        people = v["projectDelivery"].setdefault("participants", [])
        for role in dict.fromkeys(c["role"] for c in reversed(history)):
            person = m["team"][role]
            count = sum(1 for c in history if c["settled"] and c["role"] == role)
            if count and person["holder"] in public and not any(p["id"] == person["holder"] for p in people):
                people.insert(0,dict(id=person["holder"], name=person["name"], receipts=count))
    for entry in history:
        entry["name"] = m["team"][entry["role"]]["name"]
        entry["attempt"] = int(entry["unit"].split("-")[1])
        del entry["member"]
    v["development"] = dict(phase=phase, summary=text, original=m["body"]["text"], attempt=n,
                            roles=[dict(role=seat["role"], name=seat["name"],duty=seat["duty"])
                                   for seat in m["team"].values()],
                            calls=history, model=manager.model, **contents)
    if commissioned:
        from .owner_return import project
        project(manager,m,v,ready=ready)
    from .project_acceptance import delivery_progress
    delivery_progress(v)
    manager.check()
    return v

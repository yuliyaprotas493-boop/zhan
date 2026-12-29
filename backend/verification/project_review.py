"""Attest one independently tested revision. No execution of a candidate or arbitrary commands."""
import os
from pathlib import Path
from time import monotonic, sleep

from stage_e import work_order
from stage_e.change_proof import check_trial_evidence, EVIDENCE_LIMIT
from stage_e.change_review import _splice
from stage_e.engineering import live
from stage_e.work_site import apart, materials, write_copy
from .review_sources import directory, parse, read, require, digest, checksum, encode
from .review_trial import _out, _tested, _observations, observations, publish_once
from .review_context import UNRESOLVED_SUFFIX
from .review_meter import account_review, report_unresolved


def confirm_links(data,goal,operator,rid,*,sign=False,reject=False):
    """An explicit factual attestation on an accepted order. Never a new judgment."""
    try:
        return _confirm_links(data,goal,operator,rid,sign,reject)
    except (FileNotFoundError,NotADirectoryError,KeyError,TypeError,AttributeError):
        raise ValueError("复核请求、原件或本人的试用记录不匹配。") from None


def _confirm_links(data,goal,operator,rid,sign,reject):
    import fcntl
    from stage_e.decision_costs import _reader
    from stage_e.work_site import Site, command, HEX
    from .review_links import check, _owner
    require(operator.role=="reviewer" and type(rid) is str and HEX.fullmatch(rid)
            and type(sign) is type(reject) is bool and (sign or not reject))
    with command(data,goal):
        site=Site(data,goal,accepted=True)
        operator.check(site)
        inbox=directory(site.private/"reuse-requests",private=True)
        raw=read(inbox/(rid+".json"),65536)
        req=parse(raw)
        require(checksum(raw)==rid and encode(req)==raw and req["protocol"]==work_order.REUSE
                and req["goal"]==goal and req["project"]==site.ref and req["reviewer"]==site.reviewer
                and req["action"]=="confirm")
        _,original=site.trial(site.latest())
        ref=checksum(original)
        folder=directory(operator.home/ref,private=True)
        require(req["trial"]==ref and read(folder/"trial.json",work_order.LIMIT)==original
                and read(folder/"trial.decision",8192)==read(site.private/"trial-requests"/(ref+".decision"),8192))
        fd=os.open(folder,os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with _reader(site.work/"goals/.requests.sqlite3") as db:
                _owner(db,goal,req,rid)
            path=inbox/(rid+(".reject" if reject else ".sig"))
            opposite=inbox/(rid+(".sig" if reject else ".reject"))
            require(not os.path.lexists(opposite),"已有其他决定，不能重复签署。")
            choice=dict(req,action="reject") if reject else req
            if os.path.lexists(path):
                work_order.verify(site.reviewer,choice,read(path,64).hex())
                # The earlier transaction may still be writing back. No file names on replay.
                return dict(request=rid,files=[],submitted=True,rejected=reject)
            files=check(site,req)
            if sign:
                signature=operator.authorize(site,encode(choice))
                operator.check(site)
                require(not os.path.lexists(opposite))
                publish_once(path,signature)
            result=dict(request=rid,files=files,submitted=sign)
            if reject:
                result["rejected"]=True
            return result
        finally:
            os.close(fd)


def _test_copy(site,originals):
    number=site.latest()
    order=site.ticket(number)
    trial,raw=site.trial(number)
    work_order.check_trial(trial)
    given=materials(originals,trial["sources"])
    require(given==materials(site.source,trial["sources"],sealed=True))
    entry=site.entry(order)
    changed={}
    for edit in entry["result"]["edits"]:
        path=edit["path"]
        require(path not in changed)
        _,_,changed[path]=_splice(given[path],[edit])
    require({"candidate/"+p:checksum(b) for p,b in changed.items()}==trial["outputs"])
    return raw,given|changed,changed


def inspect(data,goal,operator,originals,destination):
    """Use the reviewer's own source copy, not the engineering author's writable tree."""
    for a,b in ((operator.home,originals),(data,originals),(data,destination),(operator.home,destination),
                (originals,destination)):
        apart(a,b)
    with live(data,goal,operator) as site:
        raw,files,_=_test_copy(site,originals)
        ref=checksum(raw)
        folder=_out(operator,ref)
        require(not os.path.lexists(site.folder/"approved-plan.json"),"这张工单已经通过功能审查。")
        operator.check(site)
        write_copy(destination,files)
        publish_once(folder/"trial.json",raw)
        return ref,parse(raw)


def decide(data,goal,operator,ref,tested,decision,reason,methods,logs):
    """The operator supplies the actual checks. A positive verdict alone never releases a file."""
    from stage_e import text_scope
    require(not text_scope.reserved(operator.person) and operator.person["family"].casefold()!=work_order.LOCAL_REVIEW,
            "本机审查程序不接受手填结论，请由独审端使用 judge。")
    return _record(data,goal,operator,ref,tested,decision,reason,methods,logs)


def _record(data,goal,operator,ref,tested,decision,reason,methods,logs,*,opinion=None,verify_inputs=None):
    from stage_e import text_scope
    if text_scope.reserved(operator.person):
        require(verify_inputs is not None and text_scope.program(operator.person,"reviewer")
                and opinion is None and decision=="pass")
    require(decision in ("pass","revise") and type(reason) is str and 0<len(reason.strip())<=640)
    require(1<=len(logs)<=24 and 1<=len(methods)<=24,"需要真实的测试方法和相应日志。")
    with live(data,goal,operator,exclusive=True,wait=1.5) as site:
        folder,raw,_=_tested(site,operator,ref,tested)
        if verify_inputs is not None:
            require(verify_inputs(site) is True)
        require(not os.path.lexists(site.folder/"meta.json"),"已进入施工阶段。")
        log_data=_observations(data,operator,tested,logs)
        packet=dict(requestOriginal=raw.decode(),requestSHA256=ref,decision=decision,
                    reason=reason,methods=methods,rawLogs=log_data)
        if opinion is not None:
            packet["modelReview"]=opinion
        evidence=encode(packet)
        row=dict(request=ref,decision=decision,reason=reason,evidence=checksum(evidence))
        check_trial_evidence(raw,row,evidence,site.reviewer)
        inbox=directory(site.private/"trial-requests",private=True)
        from . import review_addendum as addon
        for base,name in ((folder,"trial"),(inbox,ref)):
            if opinion and "additional" in opinion:
                require(verify_inputs is not None)
                addon.bind(base,name,opinion["additional"])
            else:
                require(not any(os.path.lexists(base/(name+suffix))
                                for suffix in (".nonconforming",addon.ASSIGNED,addon.HELD,UNRESOLVED_SUFFIX)))
        for path in (folder/"trial.evidence",inbox/(ref+".evidence")):
            if os.path.lexists(path):
                require(read(path,EVIDENCE_LIMIT)==evidence,"本版已有不同的核对证据。")
        signed=encode(operator.attest(site,row,folder/"trial.decision",inbox/(ref+".decision")))
        for parent,prefix in ((folder,"trial"),(inbox,ref)):
            publish_once(parent/(prefix+".evidence"),evidence)
            operator.check(site)
            require(site.trial(site.latest())[1]==raw)
            publish_once(parent/(prefix+".decision"),signed)
        return row


def _hold(data,goal,operator,ref,tested,raw,checks,methods,stamp,report,prior):
    """Publish a non-decision only after every response and its accounting are known."""
    from . import review_context as context
    with live(data,goal,operator,exclusive=True,wait=1.5) as site:
        folder,again,_=_tested(site,operator,ref,tested)
        inbox=directory(site.private/"trial-requests",private=True)
        require(raw==again and not os.path.lexists(inbox/(ref+".decision"))
                and not os.path.lexists(inbox/(ref+UNRESOLVED_SUFFIX))
                and not os.path.lexists(folder/("trial"+UNRESOLVED_SUFFIX))
                and not os.path.lexists(inbox/(ref+".nonconforming"))
                and not os.path.lexists(folder/"trial.nonconforming")
                and not os.path.lexists(site.folder/"approved-plan.json"))
        record=context.record(raw,checks,methods,stamp,report,prior)
        suffix=".context-final" if prior else ".context"
        signed=operator.attest(site,record,folder/("trial"+suffix),inbox/(ref+suffix))
        context.validate(raw,site.reviewer,signed)
        payload=encode(signed)
        require(len(payload)<=context.LIMIT)
        publish_once(folder/("trial"+suffix),payload)
        operator.check(site)
        publish_once(inbox/(ref+suffix),payload)
        return context.usage(record,site.latest())


def adjudicate(data,goal,operator,ref,tested,methods,logs,checks_file,*,engine=None,limit=0,token_limit=None,
               joint=False):
    """One reviewer-held program. No model authority or private key in the workbench."""
    from .engineering_judgement import judge,plan_for,verify_report,MAX_CALLS,WHOLE,timeouts
    from . import review_context as context
    from stage_e.offline_inference import CONTEXT
    require(operator.role=="reviewer" and operator.person["family"].casefold()==work_order.LOCAL_REVIEW)
    require(type(limit) is int and 0<=limit<=MAX_CALLS,"请设置 0 至 8 次的独审调用上限。")
    require(type(joint) is bool)
    if engine is not None:
        for other in (operator.home,data,tested,checks_file,*logs):
            apart(engine,other)
    with live(data,goal,operator) as site:
        folder,raw,_=_tested(site,operator,ref,tested)
        require(not os.path.lexists(site.folder/"approved-plan.json"))
        checks,observed,stamp,inputs=observations(data,operator,ref,tested,methods,logs,checks_file)
        pinned=folder/"review-input.json"
        prior=None
        inbox=directory(site.private/"trial-requests",private=True)
        prior_path=inbox/(ref+".context")
        if joint:
            require(os.path.lexists(prior_path),"尚无已核账的分片证据不足记录。")
            prior=context.read_notice(inbox,raw,site.reviewer)
            context.match_prior(raw,site.reviewer,prior,checks,methods,stamp)
            require(read(folder/"trial.context",context.LIMIT)==encode(prior))
            plan=context.supplemental(operator.home,raw,checks,prior)
            if engine is not None:
                require(limit in (0,1) and (limit==0 or token_limit is not None),
                        "补充审阅只允许单独授权一次整包调用和明确的词元上限。")
        else:
            plan=plan_for(operator.home,raw,checks)
        claimed=context.fence(operator.home,folder,inbox,plan,joint=joint)
        if not joint:
            require(not os.path.lexists(operator.home/("engineering-"+plan["order"]+"-joint"))
                    and not any(os.path.lexists(base/(name+ext)) for base,name in ((inbox,ref),(folder,"trial"))
                                for ext in (".assigned-joint",".context-final")),
                    "已有联合复核记录，请使用 --joint 核对全部用量。")
        if claimed or joint or (engine is not None and limit==0) or os.path.lexists(pinned):
            require(os.path.lexists(pinned) and read(pinned)==inputs,
                    "没有可重读的同版本审阅依据，或核对材料已经变化。")
        summary={key:plan[key] for key in ("protocol","trial","checks","engine","coverage","calls","maxTotal","maxOutput","paidLimit")}
        if joint:
            summary["priorUsage"]=context.usage(prior["record"],site.latest())
        if claimed:
            summary["replayOnly"]=True
            summary["remainingCalls"]=0
        if engine is None:
            summary["inferenceTimeoutSeconds"]=[] if claimed else timeouts(plan)
            return summary
        require(limit==0 or plan["calls"]<=limit,"独审分片超出授权。请用 review-plan 核对。")
        reserved=limit*CONTEXT if token_limit is None else token_limit
        require(type(reserved) is int and 0<=reserved<=MAX_CALLS*CONTEXT and
                (limit==0 or reserved>=plan["maxTotal"]),"词元预算不足，请核对 review-plan 的 maxTotal。")
        if limit==0:
            require(claimed,"没有已封存的同版审阅记录。")

    input_required=claimed or joint

    def activated(reserved_plan):
        nonlocal input_required
        with live(data,goal,operator,exclusive=True,wait=1.5) as site:
            require(encode(plan)==encode(reserved_plan) and _tested(site,operator,ref,tested)[1]==raw)
            context.fence(operator.home,folder,inbox,plan,joint=joint)
            if not joint:
                publish_once(pinned,inputs)
            input_required=True
            require(read(pinned)==inputs)
            row=context.activation(plan,checks,joint)
            ext=".assigned-joint" if joint else ".assigned"
            signed=encode(operator.attest(site,row,folder/("trial"+ext),inbox/(ref+ext)))
            publish_once(folder/("trial"+ext),signed)
            operator.check(site)
            publish_once(inbox/(ref+ext),signed)

    def current():
        # Never keep the host's command lock while local inference is running.
        # A short contention with a reader is harmless. Do not elide a denial.
        for turn in range(3):
            try:
                with live(data,goal,operator) as site:
                    if (os.path.lexists(site.folder/"approved-plan.json")
                            or os.path.lexists(inbox/(ref+UNRESOLVED_SUFFIX))
                            or os.path.lexists(folder/("trial"+UNRESOLVED_SUFFIX))
                            or (prior is not None and (read(prior_path,context.LIMIT)!=encode(prior)
                                or read(folder/"trial.context",context.LIMIT)!=encode(prior)))):
                        return False
                    _tested(site,operator,ref,tested)
                    return ((not input_required and not os.path.lexists(pinned) or read(pinned)==inputs)
                            and read(checks_file,16384).decode()==checks
                            and _observations(data,operator,tested,logs)==observed)
            except BlockingIOError:
                if turn<2:
                    sleep(.05)
        return False

    report=judge(engine,operator.home,raw,checks,current=current,limit=limit,
                 whole=plan["protocol"]==WHOLE,token_limit=reserved,prior=prior,on_claim=activated)
    outcome=verify_report(raw,checks,report)
    require(current() is True,"独审授权、试用版本或实测依据已变化。")
    summary.update(counts=report["counts"],elapsedMs=report["elapsedMs"],reviews=report["reviews"])
    if outcome=="无法判断":
        usage=_hold(data,goal,operator,ref,tested,raw,checks,methods,stamp,report,prior)
        return dict(summary,decision="unknown",status="insufficient",usage=usage,
                    replayOnly=True,remainingCalls=0)
    if outcome=="正向":
        decision="pass"
        reason=("独立试用通过，已连同上下文核对完整补丁。依据及反例见核对包。"
                if report["protocol"]==WHOLE else
                f"独立试用通过，已逐片核对全部修改。共 {report['calls']} 片，依据及反例见核对包。")
    else:
        decision="revise"
        issues=[f"{i} · {r['basis']} {r['counterexample']}" for i,r in
                enumerate(report["reviews"],1) if r["decision"]=="退回"]
        reason="需要修改。" + "\n".join(issues)[:610]
    opinion=dict(checks=checks,report=report,logs=stamp)
    if prior is not None:
        opinion["prior"]=prior
    row=_record(data,goal,operator,ref,tested,decision,reason,methods,logs,opinion=opinion)
    return dict(summary,**row,replayOnly=True,remainingCalls=0,usage=context.usage(opinion,parse(raw)["round"]))


def addendum(*args,**kwargs):
    """A separately authorized, single reading of new evidence by the original reviewer."""
    from .review_addendum_session import review
    return review(_record,*args,**kwargs)


def settle(data,goal,operator,ref,tested,*,deadline=None):
    from .review_delivery import delivery_wave
    def before_deadline():
        if deadline is not None:
            require(monotonic()<deadline,"本次等待已到期，未继续提交。核对后可用 settle 续办。")
    before_deadline()
    with live(data,goal,operator,exclusive=True) as site:
        if not os.path.lexists(site.folder/"meta.json"):
            return False,0
        meta=parse(read(site.folder/"meta.json",32*1024*1024))
        if meta.get("status") not in ("awaiting_review","completed"):
            return False,0
        folder,raw,changed=_tested(site,operator,ref,tested)
        decision=parse(read(folder/"trial.decision",8192))
        row=decision["record"]
        evidence=read(folder/"trial.evidence",EVIDENCE_LIMIT)
        require(row["decision"]=="pass" and decision==parse(read(
            site.private/"trial-requests"/(ref+".decision"),8192)))
        work_order.verify(site.reviewer,row,decision["signature"])
        check_trial_evidence(raw,row,evidence,site.reviewer)
        require(read(site.private/"trial-requests"/(ref+".evidence"),EVIDENCE_LIMIT)==evidence)
        wave,final=delivery_wave(site.work,goal,raw,decision,site.reviewer,changed)
        inbox=directory(site.private/"review-requests",private=True)
        for rid,request in wave.items():
            require(checksum(request)==rid and read(inbox/(rid+".json"),128*1024)==request)
            require(not os.path.lexists(inbox/(rid+".return.sig")))
            before_deadline()
            original,receipt=folder/(rid+".json"),folder/(rid+".sig")
            if os.path.lexists(receipt):
                # The reviewer may have saved a signed decision and lost the response
                # before publication. Verify those exact bytes. Never sign it again.
                from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
                from .review_packet import verify
                require(read(original,128*1024)==request)
                signature=read(receipt,64)
                verify(Ed25519PublicKey.from_public_bytes(bytes.fromhex(site.reviewer["public_key"])),signature,request)
            else:
                publish_once(original,request)
                before_deadline()
                signature=operator.authorize(site,request)
                publish_once(receipt,signature)
            operator.check(site)
            require(read(inbox/(rid+".json"),128*1024)==request and site.trial(site.latest())[1]==raw)
            before_deadline()
            publish_once(inbox/(rid+".sig"),signature)
        return final,len(wave)


def close_delivery(data,goal,operator,ref,tested,seconds):
    """Supervise this revision only. STOP, expiry, a new revision or withdrawal cannot extend the mandate."""
    require(1<=seconds<=3600)
    end=monotonic()+seconds
    count=0
    while monotonic()<end:
        try:
            final,n=settle(data,goal,operator,ref,tested,deadline=end)
            count+=n
            if n:
                print(f"独审已核对并签署本批 {n} 份实际回执。",flush=True)
            if final:
                return count
        except BlockingIOError:
            pass
        sleep(min(0.5,max(0,end-monotonic())))
    raise ValueError("本次复核等待已到期。已签记录保留，核实原件后可继续同一版本。")

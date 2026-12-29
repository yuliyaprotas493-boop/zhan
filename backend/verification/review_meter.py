"""Report a stopped review without issuing a decision or starting a new call.

Only a preserved, verifiable reply can establish usage. A missing answer
requires the original operator's explicit statement and leaves usage unknown.
"""
import fcntl
import os

from stage_e import work_order
from stage_e.engineering import live
from stage_e.work_site import apart
from . import engineering_judgement as audit, review_context as context
from .review_sources import HEX, checksum, digest, directory, encode, parse, read, require
from .review_trial import _tested, observations, publish_once


PROTOCOL="zhan.review.nonconforming.v1"
SUFFIX=".nonconforming"
CONFLICTS=(".assigned-joint",".context",".context-final",".decision",".evidence")


def _distinct(folder,prefix,*,unresolved=False):
    other=SUFFIX if unresolved else context.UNRESOLVED_SUFFIX
    require(not any(os.path.lexists(folder/(prefix+s)) for s in (*CONFLICTS,other)),
            "已有其他审阅记录，不能另行登记。")


def _meter(plan,result):
    require(plan["protocol"]==audit.WHOLE and plan["calls"]==1)
    answer=audit._receipt(plan["requests"][0],result)
    require(answer.keys()=={"decision","basis","counterexample"} and answer["decision"]=="无法判断",
            "只能核对明确存疑、理由超长的整包回执。")
    fields=(answer["basis"],answer["counterexample"])
    require(all(type(t) is str and 4<=len(t.strip())<=len(t)<=512 for t in fields)
            and any(len(t)>100 for t in fields),"答复不属于可单独核账的超长存疑回执。")
    return dict(calls=1,counts=result["counts"],elapsedMs=result["elapsedMs"],
                basisLength=len(fields[0]),counterexampleLength=len(fields[1]))


def _assigned_plan(raw,assignment):
    reviewer=parse(raw)["reviewer"]
    require(reviewer["family"].casefold()==work_order.LOCAL_REVIEW and type(assignment) is dict
            and assignment.keys()=={"record","signature"})
    claim=assignment["record"]
    work_order.verify(reviewer,claim,assignment["signature"])
    checks=claim["checks"]
    plan=audit.prepare(raw,checks,whole=True)
    require(plan["protocol"]==audit.WHOLE and plan["calls"]==1
            and encode(claim)==encode(context.activation(plan,checks,False)))
    return plan


def _record(raw,assignment,plan,methods,logs,result):
    require(type(methods) is list and 1<=len(methods)<=24
            and all(type(m) is str and 0<len(m.strip())<=640 for m in methods)
            and type(logs) is dict and 1<=len(logs)<=24
            and all(k.strip() and type(v) is str and HEX.fullmatch(v) for k,v in logs.items()))
    return dict(protocol=PROTOCOL,request=checksum(raw),assignment=assignment,methods=methods,logs=logs,
                result=result,receipt=digest(result),meter=_meter(plan,result))


def validate(raw,reviewer,doc):
    """Replay signed facts. The original nonconforming answer cannot become a verdict."""
    require(reviewer==parse(raw)["reviewer"] and type(doc) is dict and doc.keys()=={"record","signature"})
    row=doc["record"]
    work_order.verify(reviewer,row,doc["signature"])
    assignment=row["assignment"]
    expected=_record(raw,assignment,_assigned_plan(raw,assignment),row["methods"],row["logs"],row["result"])
    require(encode(row)==encode(expected))
    return row


def _unresolved(ref,assignment,plan,inputs):
    """Bind the claim and plan, without disclosing the operator's private observations."""
    require(type(inputs) is str and HEX.fullmatch(inputs))
    return dict(protocol=context.UNRESOLVED,request=ref,assignment=digest(assignment),
                plan=digest(plan),inputs=inputs)


def _stopped(folder,raw,reviewer,path):
    ref=checksum(raw)
    _distinct(folder,ref,unresolved=True)
    require(reviewer==parse(raw)["reviewer"] and not any(os.path.lexists(folder/(ref+s))
            for s in (".assigned-addendum",".held-addendum")))
    payload=read(path,4096)
    doc=parse(payload)
    require(type(doc) is dict and doc.keys()=={"record","signature"} and encode(doc)==payload)
    row=doc["record"]
    work_order.verify(reviewer,row,doc["signature"])
    signed=read(folder/(ref+".assigned"),65536)
    assignment=parse(signed)
    require(encode(assignment)==signed)
    plan=_assigned_plan(raw,assignment)
    require(encode(row)==encode(_unresolved(ref,assignment,plan,row["inputs"])))
    return row


def notice(folder,raw,reviewer):
    ref=checksum(raw)
    stopped=folder/(ref+context.UNRESOLVED_SUFFIX)
    if os.path.lexists(stopped):
        return _stopped(folder,raw,reviewer,stopped)
    path=folder/(ref+SUFFIX)
    if not os.path.lexists(path):
        require(not any(os.path.lexists(folder/(ref+s)) for s in (".assigned-addendum",".held-addendum")),
                "缺少补证审阅所依据的原始核账记录。")
        return None
    _distinct(folder,ref)
    original=read(path,context.LIMIT)
    doc=parse(original)
    require(encode(doc)==original)
    row=validate(raw,reviewer,doc)
    require(read(folder/(ref+".assigned"),65536)==encode(row["assignment"]))
    return row


def usage(row,attempt):
    return context.usage({"report":row["meter"]},attempt)


def _capture(site,operator,ref,tested,methods,logs,checks_file,receipt_sha256=None):
    """Require exact copies of the live assignment, sources, observations and one-v2 journal."""
    folder,inbox,raw,row,_,_=_source(site,operator,ref,tested,methods,logs,checks_file,receipt_sha256)
    unresolved=receipt_sha256 is None
    suffix=context.UNRESOLVED_SUFFIX if unresolved else SUFFIX
    for base,name in ((folder,"trial"),(inbox,ref)):
        _distinct(base,name,unresolved=unresolved)
        require(not any(os.path.lexists(base/(name+ext)) for ext in (".assigned-addendum",".held-addendum")))
    return folder/("trial"+suffix),inbox/(ref+suffix),raw,row


def _source(site,operator,ref,tested,methods,logs,checks_file,receipt_sha256):
    """Rebuild the exact original transaction before considering a signed notice."""
    require(work_order.awaiting_trial(site.folder,site.latest()),
            "已有独审决定、后续轮次或施工记录，不能重复处理。")
    folder,raw,files=_tested(site,operator,ref,tested,all_files=True)
    inbox=directory(site.private/"trial-requests",private=True)
    checks,observed,stamp,inputs=observations(site.data,operator,ref,tested,methods,logs,checks_file)
    require(read(folder/"review-input.json")==inputs,"试用判据、方法或实测日志已变化。")
    claim=read(folder/"trial.assigned",65536)
    assignment=parse(claim)
    plan=_assigned_plan(raw,assignment)
    require(claim==encode(assignment)==read(inbox/(ref+".assigned"),65536)
            and assignment["record"]["checks"]==checks,"原始委托记录不一致。")
    journal=directory(operator.home/("engineering-"+plan["order"]),private=True)
    expected={"plan.json"} if receipt_sha256 is None else {"plan.json","1.json"}
    require(not os.path.lexists(journal.with_name(journal.name+"-joint"))
            and {p.name for p in journal.iterdir()}==expected
            and read(journal/"plan.json")==encode(plan),"缺少原整包审阅记录，或已有其他审阅。")
    if receipt_sha256 is None:
        require(not os.path.lexists(journal.with_name(journal.name+"-addendum")))
        row=_unresolved(ref,assignment,plan,checksum(inputs))
    else:
        require(not any(os.path.lexists(base/(name+context.UNRESOLVED_SUFFIX))
                        for base,name in ((folder,"trial"),(inbox,ref))),"独审已中断，不能另行核账。")
        saved=read(journal/"1.json",context.LIMIT)
        require(checksum(saved)==receipt_sha256,"回执与独立保存的原件摘要不一致。")
        result=parse(saved)
        require(encode(result)==saved)
        row=_record(raw,assignment,plan,methods,stamp,result)
    return folder,inbox,raw,row,files,observed


def original(site,operator,ref,tested,methods,logs,checks_file,receipt_sha256):
    """Replay the raw, nonconforming v2 transaction. Do not rely on the notice alone."""
    require(type(receipt_sha256) is str and HEX.fullmatch(receipt_sha256))
    return _source(site,operator,ref,tested,methods,logs,checks_file,receipt_sha256)


def _publish(data,goal,operator,ref,tested,methods,logs,checks_file,engine,capture):
    """Publish the same signed bytes twice, rechecking all inputs across each write."""
    require(operator.role=="reviewer" and operator.person["family"].casefold()==work_order.LOCAL_REVIEW)
    engine=directory(engine)
    for other in (operator.home,data,tested,checks_file,*logs):
        apart(engine,other)
    fd=os.open(engine,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        require(audit.assets.verify(engine)["fingerprint"]==audit.assets.FINGERPRINT
                and os.path.samestat(os.fstat(fd),engine.stat()),"独审引擎与原始审阅不符。")
        with live(data,goal,operator,exclusive=True,wait=1.5) as site:
            args=(site,operator,ref,tested,methods,logs,checks_file)
            local,remote,raw,row=capture(*args)
            doc=operator.attest(site,row,local,remote)
            require(doc.keys()=={"record","signature"} and encode(doc["record"])==encode(row))
            work_order.verify(site.reviewer,row,doc["signature"])
            payload=encode(doc)
            require(len(payload)<=context.LIMIT)
            for path in (local,remote):
                require(capture(*args)==(local,remote,raw,row),"登记期间试用依据发生变化。")
                if path==remote:
                    require(read(local,len(payload))==payload)
                require(os.path.samestat(os.fstat(fd),directory(engine).stat()),"原引擎目录已变更。")
                operator.check(site)
                publish_once(path,payload)
            return row,site.latest()
    finally:
        os.close(fd)


def account_review(data,goal,operator,ref,tested,methods,logs,checks_file,*,engine,receipt_sha256):
    """An independently preserved reply may be metered, never repaired."""
    require(type(receipt_sha256) is str and HEX.fullmatch(receipt_sha256))
    def capture(*args):
        return _capture(*args,receipt_sha256)
    row,number=_publish(data,goal,operator,ref,tested,methods,logs,checks_file,engine,capture)
    return dict(status="nonconforming",trial=ref,decision="unknown",receipt=receipt_sha256,
                usage=usage(row,number),remainingCalls=0)


def report_unresolved(data,goal,operator,ref,tested,methods,logs,checks_file,*,
                      engine,assignment_sha256,plan_sha256,confirm_stopped=False):
    """Only the original operator may confirm stoppage. File absence cannot prove it."""
    require(confirm_stopped is True and all(type(h) is str and HEX.fullmatch(h)
            for h in (assignment_sha256,plan_sha256)),"请确认原进程已终止并提供原始接件与计划摘要。")
    def capture(*args):
        local,remote,raw,row=_capture(*args)
        require(row["assignment"]==assignment_sha256 and row["plan"]==plan_sha256,
                "接件或审阅计划与独立留存的摘要不符。")
        return local,remote,raw,row
    _publish(data,goal,operator,ref,tested,methods,logs,checks_file,engine,capture)
    return dict(status="unresolved",trial=ref,decision="unknown",remainingCalls=0)

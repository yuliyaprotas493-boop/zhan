"""Original operator's explicit one-call grant for an evidence addendum.

One private slot per original order, never per prompt. A different document,
changed budget or missing reply cannot make another inference available.
"""
from dataclasses import dataclass
import os
from pathlib import Path

from stage_e import work_order
from stage_e.engineering import live
from stage_e.work_site import apart
from . import engineering_judgement as audit, review_addendum as addon
from . import review_meter as meter, review_context as context
from .review_sources import directory, digest, encode, parse, read, require
from .review_trial import publish_once


@dataclass(frozen=True)
class _Inputs:
    operator: object
    ref: str
    tested: Path
    methods: list
    logs: list
    checks_file: Path
    citations: list
    observation: Path

    def collect(self,site):
        ref=self.ref
        inbox=directory(site.private/"trial-requests",private=True)
        raw_doc=read(inbox/(ref+meter.SUFFIX),addon.LIMIT)
        doc=parse(raw_doc)
        require(encode(doc)==raw_doc)
        folder,inbox,raw,old,files,originals=meter.original(
            site,self.operator,ref,self.tested,self.methods,self.logs,self.checks_file,doc["record"]["receipt"])
        require(encode(old)==encode(doc["record"]) and read(folder/("trial"+meter.SUFFIX),addon.LIMIT)==raw_doc,
                "原独审方与工作台的计量凭据不符。")
        for base,name in ((folder,"trial"),(inbox,ref)):
            addon.unique(base,name)
        selected={}
        for path,_,_ in addon.selections(self.citations):
            require(path in files,"引用的文件不在本版授权范围内。")
            selected[path]=files[path].decode()
        text=read(self.observation,6144).decode()
        require(all(text.strip()!=value.strip() for value in originals.values()),
                "实测记录和原日志相同。")
        exhibits=dict(files=selected,citations=self.citations,observation=text)
        plan,offer=addon.plan_for(raw,site.reviewer,doc,exhibits)
        return _Plan(folder,inbox,raw,doc,exhibits,plan,offer)


@dataclass(frozen=True)
class _Plan:
    folder: Path
    inbox: Path
    raw: bytes
    prior: dict
    exhibits: dict
    plan: dict
    offer: dict

    def both(self,suffix):
        return self.folder/("trial"+suffix),self.inbox/(self.plan["trial"]+suffix)

    def unused(self):
        for suffix in (addon.ASSIGNED,addon.HELD,".evidence",".decision"):
            require(not any(os.path.lexists(path) for path in self.both(suffix)),
                    "本版已有核对记录，不可发起新调用。")

    def assignment(self):
        local,remote=self.both(addon.ASSIGNED)
        doc=parse(read(local,8192))
        require(doc.keys()=={"record","signature"} and encode(doc["record"])==encode(self.offer)
                and encode(doc)==read(local,8192)==read(remote,8192))
        work_order.verify(parse(self.raw)["reviewer"],self.offer,doc["signature"])
        return doc

    def summary(self):
        keys=("protocol","trial","engine","calls","maxTotal","paidLimit","maxOutput","coverage")
        return dict({key:self.plan[key] for key in keys},grant=digest(self.offer),
                    priorUsage=meter.usage(self.prior["record"],parse(self.raw)["round"]),
                    citations=self.exhibits["citations"],
                    fullFilesInEvidence={p:len(text.encode()) for p,text in self.exhibits["files"].items()})


def _hold(site,operator,order,opinion,methods):
    """Keep a signed, terminal inconclusive judgment. It has no grant for another attempt."""
    row=addon.hold_record(order.raw,methods,opinion)
    require(addon.verify(order.raw,site.reviewer,methods,opinion)=="无法判断")
    for ext in (".decision",".evidence"):
        require(not any(os.path.lexists(path) for path in order.both(ext)))
    local,remote=order.both(addon.HELD)
    payload=encode(operator.attest(site,row,local,remote))
    require(len(payload)<=addon.LIMIT)
    publish_once(local,payload)
    operator.check(site)
    publish_once(remote,payload)


def review(record,data,goal,operator,ref,tested,methods,logs,checks_file,*,citations,observation,
           engine=None,grant=None,limit=0,token_limit=None):
    require(type(limit) is int and limit in (0,1))
    require(type(methods) is list and type(logs) is list and type(citations) is list)
    for path in (operator.home,data,tested,checks_file,*logs):
        apart(observation,path)
        if engine is not None:
            apart(engine,path)
    if engine is not None:
        apart(engine,observation)
    source=_Inputs(operator,ref,tested,methods,logs,checks_file,citations,observation)
    with live(data,goal,operator,wait=1.5) as site:
        order=source.collect(site)
        plan=order.plan
        result=order.summary()
        slot=operator.home/("engineering-"+plan["order"]+"-addendum")
        occupied=os.path.lexists(slot)
        if not occupied:
            order.unused()
        if engine is None:
            require(grant is None and not limit and token_limit is None)
            if occupied:
                result.update(replayOnly=True,remainingCalls=0)
            result["inferenceTimeoutSeconds"]=[] if occupied else audit.timeouts(plan)
            return result
        require(grant==result["grant"],"新增资料或预算已变化，请核对原始计划。")
        if occupied:
            require(limit==0 and token_limit is None,"已有增补记录，只能原样重读已经封存的结论。")
            order.assignment()
        else:
            require(limit==1 and type(token_limit) is int and token_limit==plan["maxTotal"],
                    "只允许一次本机调用，请明确授权与新计划完全相同的词元上限。")

    claimed=occupied

    def verify_inputs(site):
        require(source.collect(site)==order,"委托、实测或审阅材料已变化。")
        if claimed:
            order.assignment()
            if not occupied:
                for suffix in (addon.HELD,".evidence",".decision"):
                    require(not any(os.path.lexists(p) for p in order.both(suffix)))
        else:
            order.unused()
        return True

    def current():
        with live(data,goal,operator,wait=1.5) as site:
            return verify_inputs(site)

    def activate(reserved):
        nonlocal claimed
        with live(data,goal,operator,exclusive=True,wait=1.5) as site:
            require(encode(reserved)==encode(plan) and verify_inputs(site))
            local,remote=order.both(addon.ASSIGNED)
            signed=encode(operator.attest(site,order.offer,local,remote))
            publish_once(local,signed)
            operator.check(site)
            publish_once(remote,signed)
            claimed=True

    report=(audit._readback(slot,plan) if occupied else
            audit._execute(engine,operator.home,slot,plan,current,activate))
    require({p.name for p in slot.iterdir()}=={"plan.json","1.json","complete"}
            and read(slot/"1.json")==encode(report["results"][0]))
    old=order.prior["record"]
    opinion=dict(checks=old["assignment"]["record"]["checks"],report=report,logs=old["logs"],
                 additional=dict(prior=order.prior,exhibits=order.exhibits,assignment=order.assignment()))
    trial=parse(order.raw)
    verdict=addon.verify(order.raw,trial["reviewer"],methods,opinion)
    result.update(usage=context.usage(opinion,trial["round"]),remainingCalls=0,replayOnly=True,
                  reviews=report["reviews"],counts=report["counts"],elapsedMs=report["elapsedMs"])
    if verdict=="无法判断":
        with live(data,goal,operator,exclusive=True,wait=1.5) as site:
            verify_inputs(site)
            _hold(site,operator,order,opinion,methods)
        return dict(result,decision="unknown",status="insufficient")
    if verdict=="正向":
        decision="pass"
        reason="独立试用通过，已结合新增实测和所引源码核对完整补丁。原核账记录与本次依据均见核对包。"
    else:
        decision="revise"
        response=report["reviews"][0]
        reason="需要修改。"+response["basis"]+" "+response["counterexample"]
    signed=record(data,goal,operator,ref,tested,decision,reason,methods,logs,
                  opinion=opinion,verify_inputs=verify_inputs)
    return dict(result,**signed)

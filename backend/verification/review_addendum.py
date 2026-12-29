"""One separately granted review of new evidence. All proof checks are offline.

Readers rebuild the exact prompt from the signed trial, previous metering record,
complete cited files, line selections and a new observation. The old response is
bound to the grant but never supplied as a hint to the model.
"""
import os
import re

from stage_e import work_order
from . import engineering_judgement as audit, review_meter as meter
from .review_context import UNRESOLVED_SUFFIX
from .review_sources import checksum, digest, encode, parse, read, require


PROTOCOL="zhan.engineering.judgement.v3"
ASSIGNED=".assigned-addendum"
HELD=".held-addendum"
LIMIT=2*1024*1024
_CITE=re.compile(r"(.+):([1-9][0-9]{0,6})-([1-9][0-9]{0,6})")
_INCOMPATIBLE=(".assigned-joint",".context",".context-final",UNRESOLVED_SUFFIX)


def selections(citations):
    require(type(citations) is list and 1<=len(citations)<=8,"请指定 1 至 8 处试用源码行。")
    for item in citations:
        m=_CITE.fullmatch(item) if type(item) is str else None
        require(m,"源码引用须为相对路径:首行-末行。")
        yield m[1],int(m[2]),int(m[3])


def _excerpts(trial,exhibits):
    inventory=trial["sources"]|{p.removeprefix("candidate/"):v for p,v in trial["outputs"].items()}
    covered={}
    for path,hunk,_ in audit._changes(trial):
        match=audit._HUNK.fullmatch(hunk+"\n")
        start,n=int(match[3]),int(match[4] or 1)
        covered.setdefault(path,set()).update(range(start,start+n))
    files=exhibits["files"]
    require(type(files) is dict and 1<=len(files)<=8 and len(encode(files))<=512*1024)
    seen,lines={},{}
    excerpts=[]
    for path,first,last in selections(exhibits["citations"]):
        require(path in inventory and path in files and type(files[path]) is str)
        if path not in lines:
            raw=files[path].encode()
            require(0<len(raw)<=256*1024 and checksum(raw)==inventory[path],
                    "引文原件应为试用目录内不超过 256 KiB 的同版文件。")
            lines[path]=re.findall(r"[^\n]*\n|[^\n]+\Z",files[path])
        require(first<=last<=len(lines[path]) and last-first<80,"所引源码行超出范围。")
        selected=range(first,last+1)
        require(seen.setdefault(path,set()).isdisjoint(selected),"引用行不能重复。")
        seen[path].update(selected)
        excerpts.append(dict(path=path,first=first,last=last,text="".join(lines[path][first-1:last])))
    require(seen.keys()==files.keys()
            and any(lines[p][n-1].strip() for p,rows in seen.items() for n in rows-covered.get(p,set())),
            "请补充原补丁中看不到的实现依据。")
    return excerpts


def plan_for(raw,reviewer,prior,exhibits):
    old=meter.validate(raw,reviewer,prior)
    checks=old["assignment"]["record"]["checks"]
    require(type(exhibits) is dict and exhibits.keys()=={"files","citations","observation"})
    observation=exhibits["observation"]
    require(type(observation) is str and 8<=len(observation.strip())<=len(observation)<=1536
            and "\x00" not in observation and observation.strip() not in checks
            and checksum(observation.encode()) not in old["logs"].values()
            and observation.strip()!=old["result"]["raw"].strip(),
            "请另行提供本版独立实测的新增观察。")
    extra=dict(sourceLines=_excerpts(parse(raw),exhibits),observation=observation)
    plan=audit._prepare(raw,checks,whole=True,additional=extra)
    plan.update(protocol=PROTOCOL,previous=digest(prior),exhibits=digest(exhibits))
    grant=dict(protocol="zhan.review.addendum.grant.v1",request=checksum(raw),previous=plan["previous"],
               plan=digest(plan),exhibits=plan["exhibits"],calls=1,maxTotal=plan["maxTotal"],paidLimit=0)
    return plan,grant


def verify(raw,reviewer,methods,opinion):
    require(type(opinion) is dict and opinion.keys()=={"checks","report","logs","additional"})
    addon=opinion["additional"]
    require(type(addon) is dict and addon.keys()=={"prior","exhibits","assignment"})
    prior=addon["prior"]
    plan,grant=plan_for(raw,reviewer,prior,addon["exhibits"])
    old=prior["record"]
    require(methods==old["methods"] and opinion["checks"]==old["assignment"]["record"]["checks"]
            and opinion["logs"]==old["logs"])
    assignment=addon["assignment"]
    require(type(assignment) is dict and assignment.keys()=={"record","signature"}
            and encode(assignment["record"])==encode(grant))
    work_order.verify(reviewer,grant,assignment["signature"])
    report=opinion["report"]
    require(type(report) is dict and encode(report)==encode(audit._report(plan,report["results"])),
            "新增材料与审阅范围或计量不符。")
    return report["decision"]


def unique(folder,prefix):
    require(not any(os.path.lexists(folder/(prefix+suffix)) for suffix in _INCOMPATIBLE),
            "原版已有其他补充审阅。")


def bind(folder,prefix,additional,*,held=False):
    """Bind proof to all original workbench transactions, including the first assignment."""
    unique(folder,prefix)
    prior=additional["prior"]
    for suffix,value in ((".assigned",prior["record"]["assignment"]),
                         (meter.SUFFIX,prior),(ASSIGNED,additional["assignment"])):
        require(read(folder/(prefix+suffix),LIMIT)==encode(value),"独审委托或历史计量不符。")
    if not held:
        require(not os.path.lexists(folder/(prefix+HELD)))


def hold_record(raw,methods,opinion):
    return dict(protocol="zhan.review.addendum.insufficient.v1",request=checksum(raw),
                methods=methods,modelReview=opinion)


def status(folder,raw,reviewer,prior):
    """Only a signed complete inconclusive reply is allowed to add to billed usage."""
    ref=checksum(raw)
    unique(folder,ref)
    assigned=folder/(ref+ASSIGNED)
    held=folder/(ref+HELD)
    if not (os.path.lexists(assigned) or os.path.lexists(held)):
        return None,False
    encoded=read(assigned,8192)
    assignment=parse(encoded)
    require(encode(assignment)==encoded and assignment.keys()=={"record","signature"})
    row=assignment["record"]
    work_order.verify(reviewer,row,assignment["signature"])
    require(row["protocol"]=="zhan.review.addendum.grant.v1" and row["request"]==ref
            and row["previous"]==checksum(read(folder/(ref+meter.SUFFIX),LIMIT))
            and row["calls"]==1 and row["paidLimit"]==0)
    if not os.path.lexists(held):
        return None,True
    data=read(held,LIMIT)
    doc=parse(data)
    require(encode(doc)==data and doc.keys()=={"record","signature"})
    record=doc["record"]
    work_order.verify(reviewer,record,doc["signature"])
    opinion=record["modelReview"]
    methods=prior["methods"]
    require(encode(record)==encode(hold_record(raw,methods,opinion))
            and verify(raw,reviewer,methods,opinion)=="无法判断")
    bind(folder,ref,opinion["additional"],held=True)
    return opinion,False

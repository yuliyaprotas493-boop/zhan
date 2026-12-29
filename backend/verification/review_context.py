"""Signed evidence of an inconclusive, fully accounted review, separate from all decisions.

Only an explicit, bounded joint reading can follow a complete *segmented* record.
Lost responses and rejected changes never qualify. The old claim remains immutable.
"""
import os

from stage_e import work_order
from . import engineering_judgement as audit
from .review_sources import HEX,checksum,digest,encode,parse,read,require

PROTOCOL="zhan.review.insufficient.v1"
UNRESOLVED="zhan.review.unresolved.v1"
UNRESOLVED_SUFFIX=".unresolved"
LIMIT=2*1024*1024


def pending_review(folder,raw,reviewer):
    """Read authenticated assignments and inconclusive results without adjudicating."""
    from .review_meter import notice
    invalid=notice(folder,raw,reviewer)
    if invalid:
        if invalid["protocol"]==UNRESOLVED:
            return invalid,False,False
        from .review_addendum import status
        combined,pending=status(folder,raw,reviewer,invalid)
        return combined or invalid,pending,False
    row=latest(folder,raw,reviewer)
    if row:
        pending=row["prior"] is None and assigned(folder,raw,reviewer,joint=True)
        return row,pending,not pending and can_join(raw,row)
    return None,assigned(folder,raw,reviewer,joint=False),False


def can_join(raw,row):
    if row["report"]["protocol"]!=audit.SEGMENTED or row["report"]["calls"]<=1:
        return False
    try:
        audit.prepare(raw,row["checks"],whole=True)
        return True
    except ValueError:
        return False


def activation(plan,checks,joint):
    """Taking responsibility for a bounded read is not a receipt, verdict or charge."""
    return dict(protocol="zhan.review.assignment.v1",request=plan["trial"],plan=digest(plan),
                checks=checks,whole=plan["protocol"]==audit.WHOLE,joint=joint,
                calls=plan["calls"],maxTotal=plan["maxTotal"])


def assigned(folder,raw,reviewer,*,joint):
    path=folder/(checksum(raw)+(".assigned-joint" if joint else ".assigned"))
    if not os.path.lexists(path):
        return False
    data=read(path,65536)
    doc=parse(data)
    require(encode(doc)==data and doc.keys()=={"record","signature"})
    row=doc["record"]
    work_order.verify(reviewer,row,doc["signature"])
    plan=audit.prepare(raw,row["checks"],whole=row["whole"])
    require((not joint or row["whole"]) and encode(row)==encode(activation(plan,row["checks"],joint)))
    return True


def fence(home,operator_folder,inbox,plan,*,joint):
    """A missing journal combined with any surviving receipt must never trigger inference."""
    require(not any(os.path.lexists(base/(name+ext)) for base,name in
                    ((operator_folder,"trial"),(inbox,plan["trial"]))
                    for ext in (".nonconforming",".assigned-addendum",".held-addendum",UNRESOLVED_SUFFIX))
            and not os.path.lexists(home/("engineering-"+plan["order"]+"-addendum")),
            "本版已有中断、核账或补证记录。不能重发或改判。")
    base=home/("engineering-"+plan["order"])
    slot=base.with_name(base.name+"-joint") if joint else base
    if os.path.lexists(slot):
        return True
    clues=(".assigned-joint",".evidence",".decision",".context-final")
    if not joint:
        clues+=(".assigned",".context")
        require(not os.path.lexists(operator_folder/"review-input.json")
                and not os.path.lexists(base.with_name(base.name+"-joint")),
                "原审阅日记缺失，不能重派。")
    require(not any(os.path.lexists(root/(prefix+suffix)) for suffix in clues for root,prefix in
                    ((operator_folder,"trial"),(inbox,plan["trial"]))),
            "已有审阅交接，但日记缺失。请保留现场核对，不会重派。")
    return False


def record(raw,checks,methods,logs,report,prior=None):
    return dict(protocol=PROTOCOL,request=checksum(raw),checks=checks,methods=methods,logs=logs,
                report=report,prior=prior)


def validate(raw,reviewer,document,*,allow_prior=True):
    """Reproduce the known, inconclusive answer. Unknown process outcomes have no such proof."""
    require(type(document) is dict and document.keys()=={"record","signature"}
            and reviewer==parse(raw)["reviewer"] and reviewer["family"].casefold()==work_order.LOCAL_REVIEW)
    row=document["record"]
    work_order.verify(reviewer,row,document["signature"])
    methods,logs=row["methods"],row["logs"]
    checks,report,prior=row["checks"],row["report"],row["prior"]
    require(encode(row)==encode(record(raw,checks,methods,logs,report,prior))
            and type(methods) is list and 1<=len(methods)<=24
            and all(type(m) is str and 0<len(m.strip())<=640 for m in methods)
            and type(logs) is dict and 1<=len(logs)<=24
            and all(name.strip() and HEX.fullmatch(v) for name,v in logs.items())
            and audit.verify_report(raw,checks,report)=="无法判断","未核实完整的审阅记录。")
    if prior is not None:
        require(allow_prior and report["protocol"]==audit.WHOLE)
        match_prior(raw,reviewer,prior,checks,methods,logs)
    return row


def match_prior(raw,reviewer,prior,checks,methods,logs):
    row=validate(raw,reviewer,prior,allow_prior=False)
    report=row["report"]
    require(report["protocol"]==audit.SEGMENTED and report["calls"]>1
            and row["checks"]==checks and row["methods"]==methods and row["logs"]==logs,
            "只允许针对原件、原判据和同一批实测材料补充一次完整上下文。")
    return report


def supplemental(home,raw,checks,prior):
    """Verify the original operator journal before reserving a different kind of work."""
    reviewer=parse(raw)["reviewer"]
    prior_row=prior["record"]
    report=match_prior(raw,reviewer,prior,checks,prior_row["methods"],prior_row["logs"])
    plan=audit.prepare(raw,checks)
    folder=home/("engineering-"+plan["order"])
    require(encode(audit._readback(folder,plan))==encode(report),"原始审阅计量或结果已变化。")
    return audit.prepare(raw,checks,whole=True)


def read_notice(folder,raw,reviewer,*,second=False):
    suffix=".context-final" if second else ".context"
    data=read(folder/(checksum(raw)+suffix),LIMIT)
    doc=parse(data)
    require(data==encode(doc))
    row=validate(raw,reviewer,doc)
    require((row["prior"] is not None)==second)
    return doc


def latest(folder,raw,reviewer):
    ref=checksum(raw)
    if os.path.lexists(folder/(ref+".context-final")):
        doc=read_notice(folder,raw,reviewer,second=True)
        require(doc["record"]["prior"]==read_notice(folder,raw,reviewer))
        return doc["record"]
    if os.path.lexists(folder/(ref+".context")):
        return read_notice(folder,raw,reviewer)["record"]
    return None


def bind(folder,raw,reviewer,proof):
    """Bind a supplement to the actual original notice held by the workbench."""
    model=parse(proof)["modelReview"]
    ref=checksum(raw)
    require(not os.path.lexists(folder/(ref+UNRESOLVED_SUFFIX)),"独审已中断，不能接收审阅决定。")
    if "additional" in model:
        from .review_addendum import bind as additional
        return additional(folder,ref,model["additional"])
    prior=model.get("prior")
    require(not any(os.path.lexists(folder/(ref+s)) for s in (".assigned-addendum",".held-addendum")))
    require(not os.path.lexists(folder/(ref+".nonconforming")))
    require(not os.path.lexists(folder/(ref+".context-final")))
    if prior is not None or os.path.lexists(folder/(ref+".context")):
        require(encode(prior)==encode(read_notice(folder,raw,reviewer)))


def usage(row,attempt):
    reports=[row["report"]]
    if row.get("prior") is not None:
        reports.insert(0,row["prior"]["record"]["report"])
    if "additional" in row:
        reports.insert(0,row["additional"]["prior"]["record"]["meter"])
    totals={name:sum(r["counts"][name] for r in reports) for name in ("prompt","completion","total")}
    stats=dict(attempt=attempt,calls=sum(r["calls"] for r in reports),engine=work_order.LOCAL_REVIEW,
               elapsedMs=sum(r["elapsedMs"] for r in reports),**totals)
    if "additional" in row:
        stats["addendum"]=True
    elif len(reports)>1:
        stats["supplemental"]=True
    return stats

"""A bounded, single-role, single-workspace invocation of the installed app.

Both roles independently bind the live assignment. No author supplied verdict,
check list, matching offsets, programs or files are run by the reviewer.
"""
import os

from batch2_protocol import digest
from verification.review_sources import HEX, parse, read, require
from . import engineering, text_programs, text_scope, work_order
from .work_site import materials, write_copy


def _context(operator,order,groups,originals,changed):
    """Use only verified same-snapshot groups. No old text can direct an edit."""
    submitted=operator.home/(digest(order)+".submission")
    if os.path.lexists(submitted):
        # A publication retry preserves the exact signed account of what was
        # consulted, even if a subsequent withdrawal disallows new comparisons.
        prior=parse(read(submitted,work_order.LIMIT))
        work_order.verify(operator.person,prior["record"],prior["signature"])
        require(prior["record"]["order"]==digest(order))
        return prior["record"]["notes"]["understanding"]
    touched={name for name,raw in originals.items() if raw!=changed[name]}
    related=[set(group) for group in groups if touched.intersection(group)]
    if not related:
        return None
    names=set.union(*related)
    require(names<=originals.keys())
    missed=names-touched
    before,_=text_scope.parse_rule(text_scope.instruction(order["original"],order))
    require(all(before.encode() not in originals[k] and originals[k]==changed[k] for k in missed))
    return (f"本次逐字修订 {len(touched)} 份副本。另按获准的 {len(related)} 组共同改动记录核对了 "
            f"{len(names)} 份关联文件，其中 {len(missed)} 份没有匹配，保持原样。")


def _edit(data,goal,operator,binary,scratch):
    from .text_editor import revise
    order,groups=engineering.checkout_with_guidance(data,goal,operator,scratch/"checkout")
    # The checkout for a return contains the previous revision for comparison.
    # The owner's new instruction always applies to the registered originals.
    baseline=data/"samples" if "afterReturn" in order else scratch/"checkout"
    originals=materials(baseline,order["sources"],sealed="afterReturn" in order)
    rule=text_scope.plan(text_scope.instruction(order["original"],order),originals,
                         previous=order.get("afterReturn",{}).get("outputs"))
    changed=revise(binary,rule.before,rule.after,originals)
    require(set(changed)==set(originals) and
            {name for name in changed if changed[name]!=originals[name]}==rule.matches.keys())
    write_copy(scratch/"revision",changed)
    note=_context(operator,order,groups,originals,changed)
    engineering.submit(data,goal,operator,digest(order),scratch/"revision",dict(
        understanding=note or f"按本次要求，在 {len(rule.matches)} 份开项原件的副本中逐字修订 {sum(rule.matches.values())} 处。",
        rationale="由本机 Rust 文字程序处理，仅替换指定文字。没有执行文件或调用模型。",
        acceptance=["从本人本次原话重新定位全部匹配，独立核对改动。",
                    "其余字节、行尾、路径和未涉及的文件与开项时一致。"]))
    return "progress"


def _review(data,goal,operator,scratch):
    from verification import project_review, text_audit
    from verification.review_trial import _tested
    # Never derive the reviewer's originals from the author or its checkout.
    reference=data.parent/"reference"/"samples"
    source,tested=scratch/"originals",scratch/"tested"
    with engineering.live(data,goal,operator,wait=1.5) as site:
        require(not site.owner_decision())
        originals=materials(reference,site.sources,sealed=True)
        approved=os.path.lexists(site.folder/"approved-plan.json")
        trial,raw=site.trial(site.latest())
        ref=digest(trial)
        require(raw==work_order.encoded(trial))
        committed=os.path.lexists(site.private/"trial-requests"/(ref+".decision"))
    write_copy(source,originals)
    if not committed and not approved:
        # inspect also validates the candidate's signature and builds a fresh
        # independent trial by applying the actual edits to the reference.
        seen,packet=project_review.inspect(data,goal,operator,source,tested)
        require((seen,packet)==(ref,trial))
    else:
        # A crash may occur after signing, before writing or between waves.
        # Rebuild the very same test tree. No replacement trial or signature.
        with engineering.live(data,goal,operator,wait=1.5) as site:
            observed,copy,_=project_review._test_copy(site,source)
            require(observed==raw)
            write_copy(tested,copy)
            _tested(site,operator,ref,tested)
    text=text_scope.instruction(trial["original"],trial["submission"])
    report=text_audit.audit(text,originals,materials(tested))
    text_audit.verify(text,trial["sources"],trial["outputs"],report)
    observed=work_order.encoded(report)
    if not committed:
        log=scratch/text_scope.LOG
        with log.open("xb") as stream:
            stream.write(observed)

        def validate(site):
            frozen=materials(reference,site.sources,sealed=True)
            _,request,copy=_tested(site,operator,ref,tested,all_files=True)
            return (request==raw and frozen==originals and read(log,512*1024)==observed
                    and text_audit.audit(text,frozen,copy)==report)
        project_review._record(data,goal,operator,ref,tested,"pass",text_scope.VERDICT,
                               [text_scope.METHOD],[log],verify_inputs=validate)
        return "progress"
    evidence=parse(read(operator.home/ref/"trial.evidence",32<<20))
    require(evidence["rawLogs"]=={text_scope.LOG:observed.decode()})
    final,count=project_review.settle(data,goal,operator,ref,tested)
    return "done" if final else ("progress" if count else "wait")


def perform(job,profile,people,home,binary,current,scratch):
    slot,goal,role=job["slot"],job["goal"],job["role"]
    require(type(slot) is str and HEX.fullmatch(slot))
    data=profile.with_name("zhan-projects-"+digest(str(profile)))/slot/"project"

    class Assigned(engineering.Operator):
        def check(self,site):
            current()
            require(site.data==data and site.goal==goal and site.accepted==(job["operation"]=="links")
                    and site.engineer==people["engineer"] and site.reviewer==people["reviewer"])
            require(text_programs.binding(profile,job["owner"])==people)
            super().check(site)
            current()
    operator=Assigned(home,role,service=True)
    require(operator.person==people[role])
    try:
        if job["operation"]=="links":
            from verification.project_review import confirm_links
            # This path accepts only a completed owner's acceptance and a
            # separate current allow request. It has no owner action.
            require(role=="reviewer")
            answer=confirm_links(data,goal,operator,job["requestId"],sign=True)
            require(answer["submitted"] and answer["request"]==job["requestId"])
            return "done"
        if role=="engineer":
            return _edit(data,goal,operator,binary,scratch)
        require(role=="reviewer")
        return _review(data,goal,operator,scratch)
    except BlockingIOError:
        # Another live command can hold the same goal. Nothing may override it.
        return "wait"

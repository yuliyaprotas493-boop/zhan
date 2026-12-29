"""Archive an accepted engineering hand-off under the responsible permanent functions.

These are read-only custodial assignments after acceptance. Never attribute the external
author's implementation, the reviewer's verdict or a model invocation to an office holder.
The project remains the sole source of original text, paths, logs and source bytes.
"""
from contextlib import closing

from batch2_protocol import Refusal, digest
from . import work_order
from .local_project import read_only_records

_NOTICE = ("I confirmed only the files changed together in this accepted version. "
           "No permission to execute, edit or accept.")


def _require(ok):
    if not ok:
        raise Refusal("ENGINEERING_HANDOFF_UNAVAILABLE")


def _slot(store,member,project,goal,unit,authority):
    with closing(store._connect()) as db:
        rows=db.execute("""SELECT * FROM assignments WHERE authority_ref=? OR
            (project_id=? AND goal_ref=? AND unit_ref=? AND member_id=?)""",
            (authority,project,goal,unit,member)).fetchall()
        if not rows:
            return None
        _require(len(rows)==1)
        assignment=store._assignment(rows[0])
    _require(assignment["authority_ref"]==authority and assignment["member_id"]==member
             and assignment["project_id"]==project and assignment["goal_ref"]==goal
             and assignment["unit_ref"]==unit and assignment["seat_id"] is None
             and assignment["scope"]==["read"] and assignment["status"] in ("active","ended")
             and assignment["predecessor_id"] is None)
    return assignment


def _remember(manager,mandate,unit,member,authority,expected,*,write,check):
    """Resume valid prefixes under the existing goal lock. Never revive a retired holder."""
    store=manager.registry
    project=manager.host.scope["project_id"]
    goal=mandate["goal"]
    task=_slot(store,member,project,goal,unit,authority)
    if task is None:
        _require(write)
        check()
        store.assign_task(member,project,goal,unit_ref=unit,authority_ref=authority,scope=["read"])
        task=_slot(store,member,project,goal,unit,authority)
        _require(task is not None)
    aid=task["assignment_id"]
    if task["status"]=="active":
        _require(write)
        check()
        store.record_task_fact(aid,**expected)
    facts=[r for r in store.task_facts(project,goal,unit_ref=unit) if r["event_type"]=="handoff"]
    _require(len(facts)==1)
    fact=facts[0]
    _require(fact["member_id"]==member and fact["assignment_id"]==aid and fact["late"] is False
             and fact["related_member_id"] is None and fact["fence"] is None
             and all(fact[k]==v for k,v in expected.items()))
    if task["status"]=="active":
        check()
        store.end_assignment(aid,reason_ref=authority)
        _require(store.get_assignment(aid)["status"]=="ended")


def _lessons(entry,all_files):
    count=len({e["path"] for e in entry["result"]["edits"]})
    criteria=len(entry["result"]["acceptance"])
    if count>1:
        joint=(f"受托交回的 {all_files} 份文件中，有 {count} 份同时改动。"
               "下次改到其中一份时，先逐项核对一同改过的文件，未涉及的文件保持原样。")
    else:
        joint=(f"本次在 {all_files} 份文件中只改动一份。"
               "再次修改同一处时，先核对原件和修改前后的差异，确认能单独撤回。")
    if entry["round"]==2:
        review=f"首版被退回。复核第二版时应沿用原话，重新检验本版的 {criteria} 个条件和上次退回的问题，不能沿用旧版结论。"
    else:
        review=f"首版列出 {criteria} 个核对条件。交付时应把实写文件与独审试用的版本逐份核对，再核对签名回执。"
    return (("engineering","engineering_submission",joint),("knowledge","independent_review",review))


def candidates(manager,mandate,entry,trace,record,*,write,check):
    """Called only after _accepted, _authorship and a replay of both signed versions."""
    _require(manager.commissioned and trace["calls"]==[] and mandate["reviewProtocol"]==work_order.TRIAL
             and manager.host.rehearsal is False and entry["round"] in (1,2))
    goal=mandate["goal"]
    project=manager.host.scope["project_id"]
    receipt=digest(record["binding"])
    evidence_values=dict(engineering_submission=trace["submission"],independent_review=trace["decision"])
    result={}
    for role,kind,method in _lessons(entry,len(manager.base["inventory"])):
        person=mandate["team"][role]
        unit="handoff."+role
        iid=digest([work_order.ENGINE,trace["mandate"],unit,receipt])
        authority="accepted-handoff."+iid
        source=f"stage-e://{goal}/handoff/{iid}"
        refs=[dict(kind=kind,ref=source,sha256=evidence_values[kind]),
              dict(kind="owner_binding",ref=f"stage-e://{goal}/acceptance/binding",sha256=receipt)]
        if role=="knowledge":
            refs.append(dict(kind="trial_evidence",ref=f"stage-e://{goal}/trials/{trace['trial']}",
                             sha256=trace["independentEvidence"]))
        expected=dict(project_id=project,goal_ref=goal,unit_ref=unit,event_type="handoff",
                      source_system="stage-e",source_ref=source,evidence=refs,outcome="accepted",
                      runtime_id=iid,model_id=work_order.ENGINE,
                      details=dict(term=person["term"],role=role,trial=trace["trial"],
                                   author=digest(manager.config["engineer"]),reviewer=manager.config["reviewer"],
                                   mandate=trace["mandate"],round=entry["round"]))
        member=person["holder"]
        _remember(manager,mandate,unit,member,authority,expected,write=write,check=check)
        result[iid]=dict(member_id=member,project_id=project,evidence=refs,method=method,
            applies_to=[unit,work_order.ENGINE],model_scope=work_order.ENGINE,outcome="useful",
            conditions="仅限本项目同一授权快照与在任责任人。候选需另行确认。新任务须独立授权。",
            counterexamples="共同修改不能证明文件相互依赖。不能据此自动改文件、派工或替代新的审核。")
    return result


@read_only_records()
def review_request(manager,goal,retained=None):
    """Disclose only bound file hashes until the same project's current engineer checks out."""
    from .development_learning import _accepted, _candidates, _matches
    from .orchestrator import read_json

    host=manager.host
    record=read_json(manager.wb.gdir(goal)/"acceptance.json")
    meta=manager.wb.meta(goal)
    if retained is None:
        retained=_candidates(host,meta,record,False)
    mandate=_accepted(host,meta,record,False)
    unit="handoff.engineering"
    iid=digest([work_order.ENGINE,digest(mandate),unit,digest(record["binding"])])
    ids=record["authorExperience"]
    eid=ids[iid]
    spec=retained[iid]
    _require(manager.commissioned and host.rehearsal is False and ids.keys()==retained.keys()
             and _matches(manager.registry.get_experience(eid),spec))
    plan=host.plan(meta["proposal"]["units"][0]["run"]["input"]["plan_ref"])
    entry=host.resolve(plan["proposal"])
    touched={edit["path"] for edit in entry["result"]["edits"]}
    sources={item["path"]:item["sha256"] for item in manager.base["inventory"]}
    _require(2<=len(touched)<=4 and touched<=sources.keys()
             and spec["evidence"][0]["kind"]=="engineering_submission")
    return dict(protocol=work_order.REUSE,action="confirm",goal=goal,project=manager.ref,
                scope=host.scope,rehearsal=False,experience=eid,
                target=manager.registry.experience_review_target(eid),reviewer=host.trusted_reviewer,
                seat=mandate["team"]["review"],author=mandate["team"]["engineering"]["holder"],
                mandate=digest(mandate),signing_means=_NOTICE,unit=unit,trial=plan["trial"],
                capsule=record["binding"]["capsule"],receipt=spec["evidence"][0]["sha256"],
                files=sorted(digest([manager.ref,name,sources[name]]) for name in touched),
                method=spec["method"],conditions=spec["conditions"])

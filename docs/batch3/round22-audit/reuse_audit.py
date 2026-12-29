"""Read-only review for the R22 single-file counter comparison, never an authorization or signer."""
from delivery_audit import *
from stage_e.interaction_map import controls
from stage_e.intent_route import _choices, _SKIP
from stage_e.offline_inference import decode

NOTICE = ("I independently confirm the recorded comparison of these controls on this snapshot. "
          "I sign for the bound review term. This does not approve a new job or user acceptance.")


def permissions(r, q, rid):
    db = snapshot(r.work / "goals/.requests.sqlite3")
    rows = db.execute("SELECT previous,revision,request,grant_id,enabled FROM development_reuse "
                      "WHERE goal=? ORDER BY rowid", (r.gid,)).fetchall()
    db.close()
    prev = digest(["unasked", {k:v for k,v in q.items() if k!="grant"}])
    enabled = 0
    for earlier,current,request,grant,state in rows:
        require(request == rid and grant == q["grant"] and earlier == prev and state == 1 - enabled,
                "wrong grant or sequence")
        require(current == digest([prev, rid, "allow" if state else "stop"]), "grant chain")
        prev, enabled = current, state
    require(rows, "unrequested")
    print("Grant history", [row["enabled"] for row in rows])
    return enabled, prev


def compare(r, q, plan, proof):
    # This review only covers the second, explicit comparison on the fixed 32-file tree.
    files = {name:data.decode() for name,data in r.files.items()}
    paths = dict(enumerate(sorted(files),1))
    cs = controls(paths,files)
    row = cs[13]
    path = paths[row.file]
    require(path=="src/stage-e-genui/v9/Wishes.tsx" and row.binding=="quickText"
            and row.first==68 and row.last==70 and row.label.startswith("textarea "), "wrong control")
    code = "\n".join(files[path].splitlines()[67:70])
    require('<textarea id="wish"' in code and 'value={m.quickText}' in code
            and "m.setQuickText(e.currentTarget.value)" in code, "source binding")
    seal = digest([[[name,sha(r.files[name])] for name in paths.values()],14,
                   [row.file,row.first,row.last,row.label,row.binding]])
    require(q["entry"]==14 and q["operation"]=="多行撰写" and seal==q["controlHash"],"control digest")
    unit = q["unit"]
    final=r.rec("proposal",plan["proposal"])
    require(unit==f'proposal-{final["round"]}-2' and proof["unit"]==unit and q["receipt"]==proof["sha256"],"wrong call")
    ctx = parse(r.rec("context",proof["context"])["text"])
    enum = ctx["schema"]["properties"]["entry"]["enum"]
    choices = {f"{label} #{i}":n for i,((label,_),n) in enumerate(_choices(cs,paths,files).items(),1)}
    require(enum==[*choices,_SKIP] and sum(x.startswith("多行撰写") for x in enum)>=2, "no comparison")
    def answer(name):
        k = read(r.folder/name/"bound.json")["key"]
        iid = k["invocation_id"]
        result = read(r.pr/"units"/digest(k)/"runtime/receipts"/(iid+".json"))
        return iid, decode(result["raw"])
    _, coarse = answer(f'proposal-{final["round"]}-1')
    iid, actual = answer(unit)
    require(choices[actual["entry"]]==14 and actual["subject"].strip() in r.body["text"], "selection")
    previous = r.rec("proposal",plan["proposal"])["result"]["selection"]
    require(previous==dict(entry=14,subject=actual["subject"].strip(),understanding=actual["understanding"].strip()),
            "selection mismatch")
    print("Coarse operation (not being approved)",coarse["operation"])
    print("Independent second choice",actual["entry"],path,seal)
    return iid


def inspect_reuse(p, public, *, confirmed=False):
    require(p.parent.name=="reuse-requests" and p.suffix==".json", "request path")
    q=read(p)
    require(sha(raw(p))==p.stem==digest(q), "request bytes")
    r=Review(p,public)
    authorize(r,historical=True)
    initial=permissions(r,q,p.stem)
    for name,data in r.files.items():
        require(subprocess.check_output(["git","show",BASE+":"+name],cwd=HERE)==data, "source")
    require(read(r.work/"authority.json")["rehearsal"] is True and q["rehearsal"] is True, "not rehearsal")
    plan,verdict,outputs=r.trial(1,"")
    if verdict["decision"]=="revise":
        plan,verdict,outputs=r.trial(2,verdict["reason"])
    require(verdict["decision"]=="pass" and q["trial"]==plan["trial"],"trial")
    ref=read(r.folder/"approved-plan.json")
    require(r.rec("plan",ref)==plan,"approved plan")
    meta=read(r.folder/"meta.json")
    require(meta["goalId"]==r.gid and meta["status"]=="completed" and not meta["delegation"]["pending"], "state")
    job,=plan["jobs"]
    row,=meta["delegation"]["history"]
    value=outputs[job["output"]]
    key,bundle,scope,receipt=written(r,meta,row,plan,ref,job,value,[])
    exact(r.folder/"files",{f"work/{r.gid}/"+job["output"]:value})
    approved=r.rec("review",row["verification"]["review_ref"])
    check=r.rec("change-check",approved["check_ref"])
    bundle["history_ref"]=digest(["member_history",history(r,scope)])
    require(check["key"]==key and check["bundle"]==bundle and check["receipt_sha256"]==receipt
            and check["output_sha256"]==sha(value) and row["review"]["approved"] is True, "original check")
    prior,=[f for f in (r.pr/"review-requests").glob("*.json") if read(f)["trial"]==plan["trial"]]
    sign=raw(prior.with_suffix(".sig"))
    r.verifier.verify(sign,raw(prior))
    require(sha(raw(prior))==prior.stem and read(prior)["check"]==check and sign.hex()==approved["signature"]
            and check["authorship"]==dict(mandate=digest(r.mandate),trial=plan["trial"],
                decision=plan["decision"],independentEvidence=verdict["evidence"],calls=r.calls),"original signature")
    print("Prior delivery signature verified",prior.stem)
    report=read(r.folder/"verification-report.json")
    cont=r.folder/"continuity"
    head=read(cont/"HEAD")
    require(re.fullmatch("[0-9]+-[0-9a-f]{64}[.]json",head["capsule"]), "capsule label")
    cap=read(cont/"capsules"/head["capsule"])
    accepted=read(r.folder/"acceptance.json")
    require(cap.pop("integrity")==digest(cap)==head["integrity"]==meta["capsule"]["integrity"]
            ==q["capsule"]==report["verifiedCapsule"] and cap["goal_id"]==r.gid, "capsule")
    require(report["verdict"]=="PASS" and all(report[k] is True for k in ("integrity_passed","task_passed","ownerRequested"))
            and accepted["pending"] is False and accepted["binding"]==dict(goal=r.gid,rehearsal=True,
            capsule=q["capsule"],artifacts={"file-1":row["artifact_digest"]}), "rehearsal acceptance")
    call,=[item for item in r.calls if item["unit"]==q["unit"]]
    iid=compare(r,q,plan,call)
    eid=accepted["authorExperience"][iid]
    t=one(r.people,"SELECT * FROM experiences WHERE experience_id=?",eid)
    payload={k:t[k] for k in ("experience_id","member_id","project_id","method","conditions","counterexamples",
                              "outcome","confidence_bps","model_scope")}
    payload.update(applies_to=parse(t["applies_to_json"]),evidence=parse(t["evidence_json"]))
    target=dict(candidate_ref="experience://"+eid,candidate_sha256=digest(payload))
    seat=r.mandate["team"]["review"]
    author=r.mandate["team"]["decision"]["holder"]
    require(seat["seat"]=="core.review" and seat["holder"]!=r.trust["member"], "external signer role")
    active=one(r.people,"SELECT started_at FROM assignments WHERE assignment_id=? AND status='active' "
               "AND member_id=? AND seat_id='core.review'",seat["term"],seat["holder"])
    require(int(active["started_at"]*1000)==seat["startedMs"],"seat term")
    for member in (seat["holder"],author):
        require(one(r.people,"SELECT member_kind,status FROM members WHERE member_id=?",member)
                ==dict(member_kind="formal",status="active"),"inactive member")
    fact=one(r.people,"SELECT * FROM responsibility_facts WHERE fact_id=?",call["fact"])
    require(fact["runtime_id"]==iid and fact["member_id"]==author==t["member_id"] and
            t["project_id"]==r.scope["project_id"] and t["model_scope"]==fact["model_id"]=="Qwen3-4B-Q4_K_M"
            and t["status"]==("confirmed" if confirmed else "candidate") and t["outcome"]=="useful" and t["correction_of"] is None
            and payload["applies_to"]==["local.code.proposal","proposal.decision"]
            and payload["evidence"]==parse(fact["evidence_json"]), "candidate boundaries")
    if not confirmed:
        require(not r.people.execute("SELECT 1 FROM experience_reviews WHERE experience_id=?",(eid,)).fetchall(),
                "already reviewed")
    expected=dict(protocol="zhan.control-reuse.v1",action="confirm",goal=r.gid,project=r.source,scope=r.scope,
                  rehearsal=True,experience=eid,target=target,reviewer=r.trust,seat=seat,author=author,
                  mandate=digest(r.mandate),signing_means=NOTICE,grant=q["grant"],unit="proposal-1-2",
                  trial=plan["trial"],capsule=q["capsule"],entry=14,operation="多行撰写",controlHash=q["controlHash"],
                  receipt=call["sha256"],method=t["method"],conditions=t["conditions"])
    require(encode(expected)==raw(p),"reuse body")
    print("Candidate",target["candidate_sha256"],t["method"],t["conditions"],t["counterexamples"])
    current=Review(p,public)
    authorize(current,historical=True)
    require(initial==permissions(current,q,p.stem) and current.mandate==r.mandate
            and current.files==r.files and not any(os.path.lexists(p.with_suffix(x)) for x in ((".reject",) if confirmed else (".sig",".reject"))),
            "grant or state changed")
    require(initial[0]==1,"owner stopped reuse")
    if confirmed:
        return verify_confirmation(r,p,q,t,initial[1],call,accepted["binding"])
    print("Active request verified for a separate independent decision. No signing or user acceptance.")


def verify_confirmation(r,p,q,t,revision,call,binding):
    eid=q["experience"]
    signature=raw(p.with_suffix(".sig"))
    require(len(signature)==64,"signature")
    r.verifier.verify(signature,raw(p))
    proof=HERE/("mentor-reuse-"+p.stem[:12]+".json")
    require(sha(raw(proof))=="4c43ca5090d370d7166e8a21c6dbf6e784fe6d30cf09ddb7052e911491a5dd44"
            and read(proof)["request"]==p.stem and read(proof)["revision"]==revision
            and read(proof)["acceptanceSHA256"]==sha(raw(r.folder/"acceptance.json")), "unbound evidence")
    holder=q["seat"]["holder"]
    rev=one(r.people,"SELECT * FROM experience_reviews WHERE experience_id=?",eid)
    f=one(r.people,"SELECT * FROM responsibility_facts WHERE fact_id=?",rev["evidence_fact_id"])
    duty=one(r.people,"SELECT * FROM assignments WHERE assignment_id=?",f["assignment_id"])
    src="independent-review://control-reuse/"+p.stem
    ev=[dict(kind=k,ref=src+"/"+k,sha256=h) for k,h in
        [("request",p.stem),("signature",sha(signature)),("reviewer",digest(r.trust))]]
    why="reuse."+digest(eid)+"."+digest(ev)
    require(rev["decision"]=="confirm" and rev["reviewer_member_id"]==holder!=q["author"]
            and rev["confidence_bps"]==t["confidence_bps"] and rev["reason_ref"]==duty["authority_ref"]==why
            and parse(duty["scope_json"])==["review"] and duty["status"]=="ended" and duty["ended_at"] is not None
            and duty["seat_id"] is None and f["source_ref"]==src and f["outcome"]=="accepted"
            and not f["late"] and f["event_type"]=="review" and f["source_system"]=="independent-review"
            and parse(f["detail_json"])==dict(q["target"],reviewer_member_id=holder)
            and parse(f["evidence_json"])==ev, "C review")
    for k,v in dict(member_id=holder,goal_ref=r.gid,unit_ref=q["unit"],project_id=r.scope["project_id"]).items():
        require(f[k]==duty[k]==v,"review duty")
    ci=digest([eid,q["target"],holder,rev["review_id"],f["fact_id"],src,ev])
    origin=digest([r.source,r.gid,eid,ci,digest(r.mandate),binding,q["trial"],call])
    subject=r.rec("proposal",read(r.folder/"proposal-1.json"))["result"]["selection"]["subject"]
    require(subject=="愿望" and subject in r.body["text"],"original subject")
    print("Verified grant, source and C confirmation",revision,ci,sha(signature))
    return dict(entry=14,operation="多行撰写",subjectHash=digest([origin,subject]),controlHash=q["controlHash"],sourceHash=origin)


if __name__=="__main__":
    import sys
    inspect_reuse(*map(Path,sys.argv[1:]))


def approved_lookup(r, ref):
    """Reconstruct one live, confirmed R22 use. Never reads a substitute hint from a new caller."""
    rid="3ac56b50f3c916914094f655981f0aa6e523f832fea2bcc74d4c210a1501917d"
    p=r.pr/"reuse-requests"/(rid+".json")
    key=r.root.parent/"mentor-reviewer.json"
    require(read(key)==r.trust and r.gid=="g-170d279036"
            and sha(r.body["text"].encode())=="192b5147193f159b69751a882c672d0a1b816d942c9e4b11fb4baf3e333e916c",
            "not paired target")
    q=read(p)
    require(q["scope"]==r.scope and q["project"]==r.source and q["goal"]=="g-c8155ce4f6"
            and q["seat"]==r.mandate["team"]["review"] and q["author"]==r.mandate["team"]["decision"]["holder"]
            and "comparisons" not in Review(p,key).mandate, "source and mandate separation")
    active,revision=permissions(Review(p,key),q,p.stem)
    require(active and r.mandate["comparisons"]==[revision],"grant mismatch")
    hint=inspect_reuse(p,key,confirmed=True)
    db=snapshot(r.work/"goals/.requests.sqlite3")
    row=one(db,"SELECT mandate,record FROM development_uses WHERE goal=?",r.gid)
    db.close()
    require(row==dict(mandate=digest(r.mandate),record=ref) and
            r.rec("used-comparison",ref)==dict(mandate=digest(r.mandate),revision=revision,hint=hint),
            "unexpected source or projection")
    print("Active comparison verified",ref,hint["sourceHash"])
    def lookup(wish,operation,subject,rows,paths,files):
        require(len(r.calls)==1 and wish==r.body["text"] and operation=="多行撰写" and subject=="愿望"
                and subject in wish and digest([hint["sourceHash"],subject])==hint["subjectHash"]
                and paths==dict(enumerate(sorted(r.files),1)) and files=={k:v.decode() for k,v in r.files.items()}
                and rows==controls(paths,files), "new comparison context")
        require(all(subject.casefold() not in c.label.partition(" ")[2].casefold()
                    for i,c in enumerate(rows,1) if i!=14 and c.label.lower().startswith("textarea ")),
                "ambiguous control")
        return 14,ref
    return lookup

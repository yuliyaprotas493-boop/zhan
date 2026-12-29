"""R22 evidence only. Never writes an approval or accepts a delivery.

Run with -B and PYTHONPATH set to a separately trusted backend for schema and
decoder replay. Arguments: review-requests/<sha>.json and public reviewer.json.
--trial-only accepts a trial request as input and fails closed on a revise.
A successful run still requires an independent human decision on these bytes.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess

from proposal_audit import BASE, HERE, Review, digest, encode, one, parse, pretty, raw, read, require, sha, snapshot

CLAUSES = {"content":dict(constraints=[],text="核验指定文件及授权操作的输出摘要")}
MEANING = ("I independently checked the trial, its evidence and the exact written change "
           "against this goal. This is not user acceptance.")


def exact(folder, expected):
    """No unaccounted files, links, special nodes or empty subdirectories."""
    require(folder.resolve(strict=True) == folder, "indirect tree")
    paths = set()
    for name in expected:
        dest = folder / name
        require(dest.is_relative_to(folder) and ".." not in dest.parts, "path")
        paths.update(dest.parents)
        paths.add(dest)
        require(raw(dest) == expected[name], "output bytes")
    require(all(f in paths and not f.is_symlink() for f in folder.rglob("*")), "unexpected output")


def authorize(r, *, historical=False):
    for marker in ("REVOKED","DEVELOPMENT_REVOKED","GOVERNANCE_REVOKED"):
        require(not os.path.lexists(r.work/marker), "authority revoked")
    for marker in () if historical else ("development-paused","development-stop.json","acceptance.json"):
        require(not os.path.lexists(r.folder/marker), "not an active independent review")
    grant = read(r.work/"authority.json")
    require(grant["reviewer"] == r.trust and grant["manageSeats"] == r.scope
            and grant["development"] == dict(scope=r.scope,policy=r.policy), "grant mismatch")
    require(not r.trust["family"].casefold().startswith(("rust","qwen")), "reviewer family")
    db = snapshot(r.work/"goals/.requests.sqlite3")
    claim = one(db,"SELECT digest,goal FROM requests WHERE request=?",r.body["requestId"])
    identity = sha(json.dumps(r.body,sort_keys=True,separators=(",",":")).encode())
    require(claim == dict(goal=r.gid,digest=identity), "request claim")
    db.close()
    team = r.mandate["team"]
    require(len({p["holder"] for p in team.values()}) == len(team) == 7, "duty separation")
    for role, member in team.items():
        active = one(r.people,"SELECT member_id,assignment_id,started_at FROM assignments "
                     "WHERE status='active' AND seat_id=?",member["seat"])
        require(member["available"] and active["member_id"] == member["holder"]
                and (role == "review" or member["holder"] != r.trust["member"]), "appointment")
        if "term" in member:
            require(active["assignment_id"] == member["term"], "changed term")
        else:
            require(int(active["started_at"]*1000) <= r.mandate["at"], "newer appointment")


def history(r, unit_scope):
    # members.receipts settles history and current leases with distinct states.
    rows = r.people.execute("SELECT unit_ref,member_id,runtime_id,model_id,h.state,l.state FROM lease_history h "
                            "LEFT JOIN leases l USING(project_id,goal_ref,unit_ref,fence,assignment_id,member_id,runtime_id,model_id) "
                            "WHERE project_id=? AND goal_ref=? ORDER BY unit_ref,fence",
                            (r.scope["project_id"],r.gid)).fetchall()
    participants = []
    for row in rows:
        unit, actor, iid, model, status, current = row
        require(status == "completed" and current == "returned", "unsettled execution")
        require(actor != r.trust["member"] and iid != r.trust["instance"], "lease conflict")
        require(model == "rust" or model.casefold().startswith("qwen"), "unknown participant")
        participants.append(dict(member_id=actor,runtime_id=iid,model_family="rust" if model=="rust" else "qwen",
                                 evidence_ref=f"stage-e://{r.gid}/runtime/receipts/{iid}"))
    require(len({p["runtime_id"] for p in participants}) == len(participants), "duplicate execution")
    return dict(scope=unit_scope,participants=participants,coverage="registered_leases",legacy=False)


def written(r, meta, row, plan, ref, job, value, deps):
    unit = row["unit_id"]
    iid = row["invocation_id"]
    require(re.fullmatch("i-[0-9a-f]{32}",iid), "invocation")
    key = dict(goal_id=r.gid,revision=1,org_id=r.scope["org_id"],project_id=r.scope["project_id"],
               invocation_id=iid,attempt_id=row["attempt_id"],unit_id=unit)
    unit_scope = {k:key[k] for k in ("org_id","project_id","goal_id","revision")}
    require(all(row[k]==key[k] for k in ("goal_id","revision","attempt_id")), "execution scope")
    actor = row["member_id"]
    require(actor != r.trust["member"] and row["receiver"]["status"]=="succeeded", "executor")
    root = r.pr/"units"/digest(key)
    data = raw(root/"runtime/receipts"/(iid+".json"))
    fact = r.fact(key,actor,sha(data))
    require(fact["model_id"] == "rust", "non-Rust writer")
    path = f"work/{r.gid}/" + job["output"]
    run = dict(capabilityId="fn.fs.write",input=dict(path=path,plan_ref=ref,plan_hash=digest(plan)),outputs=[path])
    task, = (x for x in meta["proposal"]["units"] if x["id"]==unit)
    require(task["run"]==run and row["run_digest"]==sha(json.dumps(run,sort_keys=True).encode())
            and row["plan_digest"]==meta["delegation"]["plan"] and row["inputs"]==deps
            and row["outputs"]==[path] and row["lease_id"]==digest([key,row["appointment_id"]]), "dispatch")
    bundle = row["bundle"].copy()
    contract = dict(capability="fn.fs.write",key=key,scope=unit_scope,plan_ref=ref,plan_hash=digest(plan),
                    plan_digest=row["plan_digest"],run_digest=row["run_digest"],strategy="project."+digest([r.scope,job]),
                    clauses=CLAUSES,checks={"content":["sha256"]},review_required=True,policy_version=1,
                    outputs=[path],materials=job["sources"],operation=job["op"],expected_sha256=sha(value),
                    dependencies=deps,experience=None,can_correct=False,corrected=False,rework_of=None,max_chars=32768)
    require(r.rec("contract",bundle["contract_ref"])==contract, "D contract")
    manifest = {path:sha(value)}
    require(r.rec("manifest",bundle["manifest_ref"])==manifest and bundle["artifact_digest"]==digest(manifest),
            "manifest")
    cand = r.rec("candidate",bundle["candidate_ref"])
    require(cand == dict(key=key,contract_ref=bundle["contract_ref"],receipt_ref=cand["receipt_ref"],
                         artifact_digest=digest(manifest),manifest_ref=bundle["manifest_ref"],deleted=[],matched=True),
            "candidate")
    check, = bundle["evidence_refs"]
    require(r.rec("tool",check)==dict(candidate_ref=bundle["candidate_ref"],contract_ref=bundle["contract_ref"],
                                      clause_id="content",kind="sha256",passed=True), "machine evidence")
    exact(root/"candidate",{path:value})
    proof = r.rec("receipt",cand["receipt_ref"])
    require(proof["key"]==key and proof["raw"]["state"]=="succeeded"
            and proof["raw"]["invocation_id"]==iid and proof["raw"]["receipt_sha256"]==sha(data)
            and proof["provider_id"]=="local-"+digest(key) and parse(fact["evidence_json"]) ==
            [dict(kind="task_receipt",ref=f"stage-e://{r.gid}/runtime/receipts/{iid}",sha256=sha(data))], "Rust receipt")
    r.bill(iid,proof["provider_id"])
    rr = parse(data)
    require(rr["contract"]=="gen-runtime/1" and rr["capabilityId"]=="fn.fs.write" and rr["status"]=="succeeded"
            and rr["invocationId"]==iid and rr["workspace"]==str(root/"candidate")
            and rr["output"]==dict(path=path,bytes=len(value)), "Rust output")
    arts = [dict(path=path,sha256=sha(value),bytes=len(value))]
    receiver = row["receiver"]
    require(receiver["artifacts"]==arts and receiver["artifact_digest"]==row["artifact_digest"]==
            sha(json.dumps(arts,sort_keys=True).encode()) and
            all(receiver[k]==rr[k] for k in ("capabilityId","invocationId","tier","status","sandbox")), "receiver")
    receipt = meta["receipts"][unit]
    require(receipt["performedBy"]==actor and all(receipt[k]==v for k,v in receiver.items()), "delivery")
    print("Verified written unit",unit,sha(data),sha(value))
    return key,bundle,unit_scope,sha(data)


def delivery(r, path, plan, decision, outputs):
    ref = read(r.folder/"approved-plan.json")
    require(r.rec("plan",ref)==plan, "approved plan")
    meta = read(r.folder/"meta.json")
    require(meta["status"]=="awaiting_review" and meta["goalId"]==r.gid and meta["generation"]==1
            and meta["text"]==r.body["text"].strip() and meta["delegation"]["coreScope"]==r.scope, "goal state")
    jobs = {"file-"+str(i):job for i,job in enumerate(plan["jobs"],1)}
    if len(jobs)>1:
        value = pretty({k:sha(v) for k,v in outputs.items()})
        require(r.rec("source",plan["index_ref"])==dict(text=json.dumps({"index":True})), "index source")
        jobs["index"] = dict(op="index",output="manifest.json",sources=[plan["index_ref"]],expected_sha256=sha(value))
        outputs["manifest.json"] = value
    rows = meta["delegation"]["history"]
    require(len({x["unit_id"] for x in rows})==len(rows)>0, "repeated units")
    observed, expected = {}, {}
    for row in rows:
        uid = row["unit_id"]
        job = jobs[uid]
        name = job["output"]
        deps = sorted([[f"work/{r.gid}/"+x["output"],x["expected_sha256"]] for x in plan["jobs"]]) if uid=="index" else []
        expected[f"work/{r.gid}/"+name] = outputs[name]
        observed[uid] = written(r,meta,row,plan,ref,job,outputs[name],deps)
    exact(r.folder/"files",expected)
    uid = read(path)["check"]["key"]["unit_id"]
    if uid == "index":
        require(observed.keys()==jobs.keys(), "missing dependency")
        for child in plan["jobs"]:
            checksum = child["expected_sha256"]
            matches = []
            for sig in path.parent.glob("*.sig"):
                req = sig.with_suffix(".json")
                data = raw(req)
                prior = parse(data)
                if prior.get("trial") != plan["trial"]:
                    continue
                require(sha(data) == sig.stem, "prior request name")
                r.verifier.verify(raw(sig),data)
                if prior["output"] == [f"work/{r.gid}/"+child["output"]]:
                    matches.append(prior["check"]["output_sha256"])
            require(matches and all(h==checksum for h in matches), "unapproved dependency")
    key,bundle,unit_scope,receipt = observed[uid]
    current = history(r, unit_scope)
    require(len(current["participants"])==len(rows)+len(r.calls), "incomplete history")
    bundle["history_ref"] = digest(["member_history",current])
    require(r.rec("member_history",bundle["history_ref"])==current, "stale participant history")
    jobs_in = plan["jobs"] if uid=="index" else [jobs[uid]]
    inputs = []
    for job in jobs_in:
        name = job["output"].removeprefix("candidate/")
        inputs.append(dict(ref=r.items[name]["ref"],sha256=sha(r.files[name]),size=len(r.files[name])))
    trace = dict(mandate=digest(r.mandate), trial=plan["trial"],decision=plan["decision"],
                 independentEvidence=decision["evidence"],calls=r.calls)
    check = dict(method="changes.python-literal-splice.v1",key=key,bundle=bundle,inputs=inputs,
                 receipt_sha256=receipt,output_sha256=jobs[uid]["expected_sha256"],authorship=trace)
    check_ref = digest(["change-check",check])
    require(r.rec("change-check",check_ref)==check, "recorded check")
    identity = {k:r.trust[k] for k in ("member","family","instance")}
    request = dict(protocol="zhan.development.approval.v1",scope=r.scope,signing_means=MEANING,
                   public_key=r.trust["public_key"],reviewer=identity,check_ref=check_ref,check=check,
                   clauses=CLAUSES,plan_ref=ref,output=[f"work/{r.gid}/"+jobs[uid]["output"]],
                   original=plan["objective"],acceptance=plan["acceptance"],baseline=r.source,trial=plan["trial"])
    require(raw(path)==pretty(request) and sha(pretty(request))==path.stem, "exact request")
    require(read(r.folder/"meta.json")==meta, "goal changed")
    exact(r.folder/"files",expected)
    require(not os.path.lexists(path.with_suffix(".sig")), "request already signed")
    print("Reconstructed request",path.stem,"No signature or acceptance issued.")


def check_binding(path, trial_only, goal, trial):
    """Pin each review to an explicit order even in a shared private mailbox."""
    packet = read(path)
    actual = packet["goal"] if trial_only else packet["check"]["key"]["goal_id"]
    trial_hash = path.stem if trial_only else packet["trial"]
    require((goal is None and trial is None) or (actual == goal and trial_hash == trial),
            "wrong goal or trial")
    return actual


def inspect(path, public, trial_only, goal=None, trial=None):
    expected = "trial-requests" if trial_only else "review-requests"
    require(path.parent.name==expected and path.suffix==".json" and sha(raw(path))==path.stem,"request identity")
    actual = check_binding(path,trial_only,goal,trial)
    r = Review(path,public)
    require(r.gid == actual, "goal mismatch")
    authorize(r, historical=trial_only)
    for name, data in r.files.items():
        base = subprocess.check_output(["git","show",r.revision+":"+name],cwd=HERE)
        require(data==base,"changed source")
    feedback = ""
    for n in (1,2):
        plan, decision, outputs = r.trial(n,feedback)
        if trial_only and path.stem==plan["trial"]:
            require(decision["decision"]=="pass","prior independent trial was returned for revision")
            authorize(r)
            print("Trial evidence only; no delivery approved")
            return
        if decision["decision"]=="pass":
            break
        feedback = decision["reason"]
    require(not trial_only and decision["decision"]=="pass", "no valid passing trial")
    require({x.name for x in r.folder.glob("proposal-*-*")}=={x["unit"] for x in r.calls}, "unresolved proposal")
    delivery(r,path,plan,decision,outputs)
    r.people.close()
    r.money.close()
    latest = Review(path, public)
    authorize(latest)
    require(latest.mandate == r.mandate and latest.scope == r.scope and latest.base == r.base,
            "authorization changed during check")
    require(all(raw(r.project/k)==v for k,v in r.files.items()), "source changed during check")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request",type=Path)
    parser.add_argument("reviewer",type=Path)
    parser.add_argument("--trial-only",action="store_true")
    parser.add_argument("--expected-goal")
    parser.add_argument("--expected-trial")
    args = parser.parse_args()
    try:
        inspect(args.request.absolute(),args.reviewer.absolute(),args.trial_only,args.expected_goal,args.expected_trial)
    except (ValueError,KeyError,OSError,RuntimeError) as exc:
        raise SystemExit("STOP: "+str(exc))

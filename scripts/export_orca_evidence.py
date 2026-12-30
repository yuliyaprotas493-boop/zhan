"""Export one manual text goal from a stopped, isolated Orca test directory.

Run in the original source checkout with Python -I -B. The directory must
contain config.json and channel-tasks.json at their original enrolled paths.
No service, provider, owner session, signing, repair or account mutation.
"""
import argparse
from base64 import b64encode
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys
import time

backend = Path(__file__).resolve().parents[1] / "backend"
PACKAGED = (backend.parent / "manifest.json").is_file()
if PACKAGED:
    sys.dont_write_bytecode = True
sys.path[:0] = [str(backend),str(backend / "orca")]
from stage_e import orca_evidence as evidence
import mobile_goal as mobile
import review_receipt
import step_proof


def require(ok):
    if not ok:
        raise ValueError("invalid isolated source")


def private(path):
    info = path.lstat()
    require(path.is_absolute() and path.resolve() == path and stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.getuid() and not info.st_mode & 0o077)


def returns(store, root, child):
    """Verify rejection history without invoking a reviewer or authorizing work."""
    import goal_review
    import repair_evidence
    import task_text
    history = child.get("textAttemptHistory",[])
    require(type(history) is list and len(history) <= 3)
    current = child.get("textExecution") or {}
    pending = current.get("status") == "review_rejected"
    rows = []
    for index in range(len(history)+int(pending)):
        archived = index < len(history)
        run = history[index]["execution"] if archived else current
        review = review_receipt.review_receipt_view(run)
        require(run["status"] == "review_rejected" and review and review["approved"] is False
                and review["method"] == run["review"]["method"] and review["reviewer"] == "menxia.1"
                and run["seat"] == child["owner"] and run["action"] == child["goalStep"]["action"]
                and run["effort"] == child["goalStep"]["effort"]
                and task_text.mr.org.permits(review["reviewer"],"review",author_seat=run["seat"])
                and (run["repairRevision"] < child["revision"] if archived else
                     run["repairRevision"] == child["revision"] and child["state"] == "paused"))
        # The preceding attempts determine the prompt and invocation slot.
        task = dict(child,textAttemptHistory=history[:index],textExecution=run)
        prior = repair_evidence._Prior(store,task)
        require(sha256(prior.text_input(task["id"]).encode()).hexdigest() == run["inputDigest"])
        output = task_text.read_output(root,task,store)
        require(not archived or history[index]["output"] == output)
        if review["method"] == "model":
            marker = run["autoReview"]
            require(marker["status"] == "recorded" and marker["claimRevision"]+1 == run["repairRevision"]
                    and marker["invocation"] == run["review"]["modelEvidence"]["invocation"])
            goal_review.verify_model_review(prior,root,task,output)
        else:
            require(review["method"] == "operator" and "modelEvidence" not in run["review"])
        reason = run["review"]["evidence"]
        row = dict(revision=run["repairRevision"],claimRevision=run["claimRevision"],
                   evidenceDigest=sha256(reason.encode()).hexdigest(),
                   **{k:review[k] for k in ("reviewer","method","decision","outputDigest")})
        if evidence.visible_reason(reason):
            row["reason"] = reason
        rows.append(row)
    if history and current:
        require(type(current["claimRevision"]) is int and current["claimRevision"] <= child["revision"]
                and current["claimRevision"] > history[-1]["execution"]["repairRevision"]
                and current["inputDigest"] == sha256(store.text_input(child["id"]).encode()).hexdigest())
    return rows


def deliveries(path, config, row, loaded, store, steps, indexes):
    # The old list action creates workspace directories, takes file locks and
    # can run Git write-tree. Use the read-only context and phase record only.
    import engineering_worktree as wt
    import goal_engineering as ge
    root = path.parent
    task, goal, children = loaded
    policy = row["engineering"]
    require(policy["planDigest"] == goal["digest"])
    for dest in [policy["repo"], *(s["destination"] for s in ge.delivery_specs(policy))]:
        candidate = Path(dest)
        require(candidate.resolve() == candidate and candidate != root and candidate.is_relative_to(root))
    rows = mobile.delivery_rows(policy,goal,task,children,store)
    for item in rows:
        require(item["state"] != "requires_recheck")
        if item["state"] != "delivery_recorded":
            continue
        delivery = item["deliveryId"]
        i = indexes[item["taskId"]]
        current,_,child,proof,files,_,guard,_ = wt._context(path,row["id"],delivery)
        require(current == config and children[i] == child and guard()
                and len(files) == proof["filesVerified"])
        home = root/"bot-workspaces"/child["owner"]/"engineering-worktrees"/delivery
        phase = "absent"
        if home.exists():
            wt._private_dir(home)
            record = wt._read_record(home)
            require(record["goalId"] == row["id"] and record["taskId"] == child["id"]
                    and record["deliveryId"] == delivery and record["baseCommit"] == proof["baseCommit"]
                    and record["repo"] == policy["repo"] and record["worktree"] == str(home/"worktree")
                    and record["phase"] in ("candidate","creating","cleanup"))
            phase = record["phase"]
            tree = home/"worktree"
            if phase == "candidate" and (not tree.is_dir() or wt._inventory_hash(tree) != record["inventorySha256"]
                    or any(not (tree/p).is_file() or wt.ep.read_regular(tree/p,wt.ea.MAX_FILE) != content
                           for p,(_,content) in files.items())):
                phase = "changed"
        steps[i]["delivery"] = dict(revision=child["revision"],phase=phase,**{k:proof[k] for k in
            ("baseCommit","deliveryId","patchSha256","outputDigest","filesVerified")})


def snapshot(root, goal_id):
    import seat_files
    private(root)
    # Offline, quiescent input only. Reject links and devices before Orca opens any receipts.
    for entry in root.rglob("*"):
        info = entry.lstat()
        require(info.st_uid == os.getuid() and not info.st_mode & 0o022 and
                (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode) and info.st_nlink == 1))
    path, db = root / "config.json", root / "channel-tasks.json"
    require(path.is_file() and db.is_file())
    raw = json.loads(path.read_bytes())
    require(raw["db"] == str(db) and raw["dataDir"] == str(root)
            and all(not {"delegation","approvedPlan"} & item.keys() for item in raw["goals"]))
    grant = next(item["authorizationDigest"] for item in raw["goals"] if item["id"] == goal_id)
    original = mobile.ChannelTasks.goal_view(db,goal_id).get_task(goal_id)["goalContract"]
    require(original.get("originKind","manual") == "manual"
            and not {"intentMaterials","intentOwner","delegationBinding"} & original.keys())
    config,row,store,loaded = mobile._access(path,goal_id,grant,readonly=True,observe_only=True)
    task,goal,children = loaded
    require(original == goal and goal["contract"]["expiresAt"] > time.time()
            and task["state"] not in ("paused","failed","cancelled"))
    indexes = {child["id"]:i for i,child in enumerate(children)}
    states = mobile.runner.snapshot_states(store,children)
    status = mobile.runner.goal_response.status(task,goal,goal_id,[{"state":s} for s in states.values()],
                                               mobile.runner.gc.plan_snapshot(store,task),time.time())
    accepted = {child["goalStep"]["key"]:child for child in children if states[child["id"]] == "accepted"}
    if accepted:
        step_proof.require(store,root,accepted.values())
    steps = []
    for child in children:
        state = states[child["id"]]
        step = dict(seat=child["owner"],action=child["goalStep"]["action"],
                    state=state if state in evidence._STATES else "waiting",
                    revision=child["revision"],repairs=len(child.get("textAttemptHistory",[])),
                    depends=[indexes[n] for n in child["goalStep"]["dependencyIds"]])
        execution = child.get("textExecution") or {}
        review = review_receipt.review_receipt_view(execution)
        rejected = returns(store,root,child)
        if rejected:
            step["returns"] = rejected
        if state == "accepted":
            require(review and review["approved"] and review["method"] == execution["review"]["method"])
            step["outputDigest"] = execution["outputDigest"]
            step["review"] = dict(revision=child["revision"],
                evidenceDigest=sha256(execution["review"]["evidence"].encode()).hexdigest(),
                **{k:review[k] for k in ("reviewer","method","decision","outputDigest")})
        else:
            require(child["state"] != "completed")
        steps.append(step)

    if "engineering" in row:
        deliveries(path,config,row,loaded,store,steps,indexes)
    files = []
    specs = row.get("attachments",{})
    trusted = seat_files.artifact_root(root)
    visible = seat_files.download(specs,accepted,"files",trusted)["files"]
    require(len(visible) == len(specs))
    total = 0
    for item in visible:
        spec = specs[item["name"]]
        source = accepted[item["step"]]
        kind = Path(item["name"]).suffix.lower()[1:]
        require(kind in ("png","jpeg","jpg","pdf","md","markdown","txt")
                and not evidence.PRIVATE_FILE.search(spec["path"][len(str(trusted)):])
                and not any(p.startswith(".") for p in Path(spec["path"]).relative_to(trusted).parts))
        content = seat_files._open_artifact(spec["path"],trusted,seat_files.LIMIT)
        total += len(content)
        require(total <= evidence.LIMIT * 3 // 4)
        files.append(dict(step=indexes[source["id"]],revision=source["revision"],outputDigest=spec["outputDigest"],
                          sha256=spec["sha256"],kind=kind,size=len(content),base64=b64encode(content).decode()))
    mobile.confirm_read(path,config,row,store,loaded)
    current,_,latest,fresh = mobile._access(path,goal_id,grant,readonly=True,observe_only=True)
    require(current == config and fresh == loaded)
    if accepted:
        step_proof.require(latest,root,[t for t in fresh[2] if t["goalStep"]["key"] in accepted])
    for child,step in zip(fresh[2],steps):
        if "returns" in step:
            require(returns(latest,root,child) == step["returns"])
    mobile.confirm_read(path,current,row,latest,fresh)
    result = dict(schema="orca-evidence/v1",at=evidence.now(),expires=int(status["expiresAt"]*1000),
                  phase=status["phase"],planRevision=status["planRevision"],dispatchCount=status["dispatchCount"],
                  steps=steps,files=files)
    evidence.project(result,evidence.now())
    return result


class PackageOutput(ValueError):
    pass


def export(root, goal_id, out):
    if PACKAGED and out.resolve().is_relative_to(backend.parent):
        raise PackageOutput
    private(out)
    require(not out.is_relative_to(root) and not root.is_relative_to(out))
    data = json.dumps(snapshot(root,goal_id),separators=(",",":"),allow_nan=False).encode()
    require(len(data) <= evidence.LIMIT)
    with os.fdopen(os.open(out/evidence.NAME,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb") as target:
        target.write(data)
    return sha256(data).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--isolated-root",type=Path,required=True)
    parser.add_argument("--goal",required=True)
    parser.add_argument("--out",type=Path,required=True,help="安装包外已有私有目录的绝对路径")
    args = parser.parse_args()
    try:
        print(export(args.isolated_root,args.goal,args.out))
    except PackageOutput:
        sys.exit("请将 --out 指向安装包外已有的私有目录。")
    except Exception:
        sys.exit("无法导出。请核对隔离目录、目标登记、期限、原版步骤凭据、附件和输出位置。")

"""Private subprocess for one V9 owner request. No web server, external adapter or shell."""
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]


def _evidence(expected):
    return "本人在本机 V9 核对本版文字成果后点击签收。成果摘要 "+expected["output"]


def _view(directory, expected, contract):
    """Match the exact enrolled root, step, review and UTF-8 attachment before accepting."""
    import mobile_goal
    import step_proof
    from stage_e.orca_local_goal import _read, _private, require
    from stage_e.dialogue_math import discrepancies
    db=directory/"ledger"
    _private(db)
    cfg=db/"config.json"
    original=_read(directory/"contract.json")
    require(original==contract)
    config=mobile_goal.wake.read_config(cfg)
    require(config["dataDir"]==str(db) and config["db"]==str(db/"channel-tasks.json"))
    row,=config["goals"]
    key, grant=row["id"],row["authorizationDigest"]
    _,_,store,(root,goal,children)=mobile_goal._access(cfg,key,grant,readonly=True)
    step,=children
    require(key==expected["goal"] and goal["contract"]==original and step["revision"]==expected["revision"] and
            mobile_goal.runner.step_state(store,step)=="accepted")
    step_proof.require(store,db,children)
    vote=step["textExecution"]["review"]
    require(vote["method"]=="model" and vote["reviewer"]=="menxia.1" and vote["approved"] is True and
            vote["outputDigest"]==expected["output"] and
            hashlib.sha256(vote["evidence"].encode()).hexdigest()==expected["review"])
    results=mobile_goal.execute(cfg,key,grant,"results",owner=True)
    work,=results["results"]
    require(work["sha256"]==expected["output"]==hashlib.sha256(work["output"].encode()).hexdigest()
            and not discrepancies(work["output"]))
    from stage_e.orca_local_goal import _stamp
    import seat_files
    archive=seat_files.artifact_root(db)
    _private(archive)
    path=archive/"result.txt"
    stamp=_stamp(path)
    require(stamp[2]==len(work["output"].encode())<=65536)
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
        require(f.read(65537)==work["output"].encode() and _stamp(path)==stamp)
    done=root["state"]=="completed"
    require(goal.get("acceptanceEvidence")==(_evidence(expected) if done else None))
    return (cfg,key,grant,results["token"],done)


def _operate(directory, request, owner):
    from stage_e.orca_local_goal import Goal, _read, _private, require
    from stage_e.orca_local_bridge import Engine
    from stage_e.local_project import _publish
    import export_orca_evidence
    import mobile_goal

    identity=_private(directory)
    def authorized():
        return (os.getppid()==owner and (request["op"]=="check" or not os.path.lexists(directory/"STOP")) and
                _private(directory)==identity)

    require(authorized() and request["contract"]==_read(directory/"contract.json"))
    if request["op"] in ("accept","check"):
        args=(directory,request["expected"],request["contract"])
        cfg,key,grant,token,accepted=_view(*args)
        if request["op"]=="accept" and not accepted:
            require(authorized())
            # No browser-supplied command, actor, path or operator text.
            proof=_evidence(request["expected"])
            with socket.socket(fileno=request["gate"]) as parent:
                parent.settimeout(3)
                parent.sendall(b"?")
                require(parent.recv(1)==b"+" and authorized())
            mobile_goal.execute(cfg,key,grant,"accept "+token+" "+proof,owner=True)
            accepted=_view(*args)[-1]
            require(accepted is True)
        return dict(accepted=accepted,**request["expected"])

    require(request["op"]=="start")
    class BoundGoal(Goal):
        def current(self):
            return authorized() and super().current()
    engines={}
    for role in ("author","review"):
        engines[role]=Engine.open(Path(request[role]))
        require(engines[role].name==request["models"][role] and authorized())
    goal=BoundGoal(directory/"ledger",directory/"contract.json",engines,
                   auto_review=True,repair_limit=1,review_arithmetic=True)
    result=goal.run(enable_local=True,limit=4,threads=request["threads"])
    require(authorized() and result["ownerAccepted"] is False)
    if result["outcome"]=="approved":
        result["attachmentSha256"]=goal.attach()
    out=directory/"export"
    out.mkdir(mode=0o700)
    result["evidenceSha256"]=export_orca_evidence.export(goal.root,goal.id,out)
    require(authorized())
    from stage_e.orca_local_goal import _stamp
    path=directory/"ledger"/"local-usage.jsonl"
    stamp=_stamp(path)
    require(0<stamp[2]<=65536)
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
        result["usageSha256"]=hashlib.sha256(f.read(65537)).hexdigest()
    require(_stamp(path)==stamp and authorized())
    _publish(directory/"finish.json",result)
    return result


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode or len(sys.argv)!=2:
        raise ValueError
    owner=os.getppid()
    os.umask(0o077)
    os.environ.clear()
    binary=ROOT/"backend/core-rust/target/release/console-core"
    sys.path[:0]=[str(ROOT/"backend"),str(ROOT/"backend/orca"),str(ROOT/"scripts")]
    folder=Path(sys.argv[1])
    with TemporaryDirectory(prefix="zhan-local-request-") as tmp:
        os.environ.update(PATH=os.defpath,HOME=tmp,TMPDIR=tmp,LANG="C.UTF-8",
                          CONSOLE_CORE_BIN=str(binary),CONSOLE_DATA_DIR=str(folder/"ledger"))
        request=json.loads(sys.stdin.buffer.read(65537))
        result=_operate(folder,request,owner)
        print(json.dumps(result,ensure_ascii=False))


if __name__=="__main__":
    try:
        main()
    except Exception as error:
        # Keep original message content, local paths and model diagnostics private.
        import traceback
        events=[frame.name+"@"+str(frame.lineno) for frame in traceback.extract_tb(error.__traceback__)[-5:]]
        print(json.dumps(dict(error=type(error).__name__,locations=events)))
        sys.exit(1)

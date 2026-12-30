"""An isolated manual Orca text goal. No chat grants, delegations, tools or owner sign-off."""
from base64 import b64encode
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from time import time

from . import orca_evidence
from .legacy_source import _document, _sensitive
from .orca_local_bridge import require, serving


def _stamp(path):
    info=path.lstat()
    require(path.is_absolute() and path.resolve(strict=True)==path and stat.S_ISREG(info.st_mode)
            and info.st_uid==os.getuid() and not info.st_mode & 0o077 and info.st_nlink==1)
    return (info.st_dev,info.st_ino,info.st_size,info.st_ctime_ns,info.st_mtime_ns)


def _private(path):
    info=path.lstat()
    require(path.is_absolute() and path.resolve(strict=True)==path and stat.S_ISDIR(info.st_mode)
            and info.st_uid==os.getuid() and not info.st_mode & 0o077)
    return info.st_dev,info.st_ino


def _read(path):
    before=_stamp(path)
    require(0<before[2]<=65536)
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as stream:
        raw=stream.read(65537)
    require(len(raw)==before[2] and _stamp(path)==before)
    return _document(raw)


def contract_at(path):
    import model_resources as mr
    from channels import goal_contract
    doc=_read(path)
    require(not _sensitive(doc) and not {"contextFiles","images","imageScope"} & set(doc)
            and doc.get("allowSubscription",False) is False)
    goal_contract.validate(doc,mr.org.permits)
    require(doc["expiresAt"]>time() and len(doc["steps"])==1)
    step=doc["steps"][0]
    require(step["action"] in orca_evidence._ACTIONS.get(step["seat"],()) and not step["dependsOn"]
            and step["effort"] in ("min","default","max")
            and mr.org.permits("menxia.1","review",author_seat=step["seat"]))
    return doc


def _outcome(state,decision,conflicts):
    if decision in ("reject","conditional"):
        return "rejected" if decision=="reject" else "conditional"
    if state=="review_required" and not decision:
        return "awaiting_review"
    return "approved" if decision=="approve" and state=="accepted" and not conflicts else "blocked"


class Goal:
    """One fresh directory and one immutable, operator-supplied original contract."""
    def __init__(self,root,contract,engines,*,auto_review,repair_limit,review_arithmetic=False):
        import mobile_goal as mobile
        import model_resources as mr
        import resource_config as cfg
        from task_snapshot import JsonSnapshot

        require(type(auto_review) is bool and type(repair_limit) is int and 0<=repair_limit<=3
                and type(review_arithmetic) is bool and (auto_review or not review_arithmetic)
                and (not repair_limit or auto_review)
                and set(engines)==({"author","review"} if auto_review else {"author"})
                and len({e.fingerprint for e in engines.values()})==len(engines))
        require(root.is_absolute() and root.resolve()==root and not os.path.lexists(root)
                and not root.is_relative_to(Path(__file__).resolve().parents[2])
                and all(not root.is_relative_to(e.root) for e in engines.values()))
        self.contract_path=contract
        self.contract=contract_at(contract)
        self.engines=dict(engines)
        self.review_arithmetic=review_arithmetic
        self.root=root
        self.db=root/"channel-tasks.json"
        self.enrollment=root/"config.json"
        self.step=self.contract["steps"][0]
        root.mkdir(mode=0o700)
        self.identity=_private(root)
        author=self.step["seat"]
        store=mobile.ChannelTasks(self.db)
        store.create_channel("本机文字任务","muse.1",members=[author] if author!="muse.1" else [],channel_id="local")
        task=store.create_goal("local",self.contract)
        self.id=task["id"]
        self.step_id=task["goalContract"]["stepIds"][self.step["key"]]
        self.plan=task["goalContract"]["digest"]
        self.row=dict(id=self.id,authorizationDigest=mobile.wake.authorization_digest(self.db,task),
                      autoReview=auto_review,repairLimit=repair_limit)
        self.config=dict(version=1,db=str(self.db),dataDir=str(root),goals=[self.row])
        JsonSnapshot(self.enrollment).commit(None,self.config)
        rev=cfg.snapshot(root,mr)[3]
        rev=cfg.change(root,mr,rev,sources=dict(version=1,sources=[e.policy() for e in engines.values()]))
        for role,engine in engines.items():
            rev=cfg.change(root,mr,rev,seat=author if role=="author" else "menxia.1",bindings=[engine.binding()])
        self.pins={p:_stamp(p) for p in (contract,self.enrollment,root/"model-sources.json",root/"organization.json")}
        require(self.contract==contract_at(contract) and mobile.wake.read_config(self.enrollment)==self.config)
        self.active=None

    def current(self):
        try:
            return (time()<self.contract["expiresAt"] and _private(self.root)==self.identity
                    and all(_stamp(p)==expected for p,expected in self.pins.items()))
        except (OSError,ValueError,RuntimeError):
            return False

    def _load(self):
        import mobile_goal as mobile
        require(self.current())
        config,row,store,loaded=mobile._access(self.enrollment,self.id,self.row["authorizationDigest"],
                                               readonly=True,observe_only=True)
        root,goal,children=loaded
        require(self.current() and self.config==config and self.row==row and goal["digest"]==self.plan
                and goal["contract"]==self.contract and goal.get("originKind","manual")=="manual"
                and not {"intentMaterials","intentOwner","delegationBinding"} & set(goal)
                and len(children)==1 and children[0]["id"]==self.step_id and root["id"]==self.id)
        return store,root,goal,children[0]

    def claim(self,role,thread,run_id,prompt):
        """Bind an AG-UI request to the ledger claim and published in-flight request."""
        import mobile_goal as mobile
        import model_resources as mr
        import review_execution
        import task_text
        require(role==self.active and role in self.engines)
        ledger=_stamp(self.db)
        _,root,_,task=self._load()
        # The public goal projection intentionally lacks execution guards.
        store=mobile.ChannelTasks(self.db)
        require(store.get_task(self.step_id)==task and store.get_task(self.id)==root)
        engine=self.engines[role]
        run=task["textExecution"]
        owner=self.step["seat"]
        require(root["state"] in ("queued","waiting") and run["seat"]==owner==task["owner"]
                and run["scope"]==task_text.scope_of(self.root) and run["allowSubscription"] is False)
        if role=="author":
            marker=run
            seat,action,author,effort=owner,self.step["action"],None,self.step["effort"]
            require(store.text_authorized(task["id"],seat,run["invocation"],task["revision"],prompt))
        else:
            marker=run["autoReview"]
            seat,action,author,effort="menxia.1","review",owner,"max"
            _,_,actual,original=review_execution.check_task(store,self.root,task)
            require(self.row["autoReview"] and marker["reviewer"]==seat and marker["action"]==action
                    and marker["rootRevision"]==root["revision"] and marker["authorModel"]==actual
                    and actual["model"]==self.engines["author"].name and actual["model"]!=engine.name
                    and marker["authorInvocation"]==run["invocation"] and original==prompt)
        invocation=marker["invocation"]
        require(marker["status"]=="claimed" and marker["claimRevision"]==task["revision"]
                and mr.identifier(invocation) and mr.org.permits(seat,action,author_seat=author))
        path=self.root/"resource-receipts"/(invocation+".json")
        stamp=_stamp(path)
        receipt=_read(path)
        request=[seat,action,author,prompt,["text"],effort,False]
        fingerprint=sha256(json.dumps(request,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        require(receipt["state"]=="in_flight" and receipt["invocation"]==invocation and receipt["seat"]==seat
                and receipt["action"]==action and receipt["fingerprint"]==fingerprint
                and receipt["dispatchGeneration"]==marker["dispatchGeneration"] and len(receipt["attempts"])==1)
        attempt=receipt["attempts"][0]
        require(attempt["runId"]==run_id and attempt["sessionId"]==thread and attempt["protocol"]=="ag-ui"
                and attempt["state"]=="prompt_started" and attempt["sourceId"]==engine.source
                and attempt["model"]==engine.name and attempt["platform"]=="AG-UI"
                and attempt["quotaPool"]=="local-cpu" and attempt["effort"]=="default")
        def active():
            return role==self.active and self.current() and ledger==_stamp(self.db) and stamp==_stamp(path)
        require(active())
        return invocation,active

    def run(self,*,enable_local,limit,threads):
        import mobile_goal as mobile
        import task_text
        from .dialogue_math import discrepancies
        actions=[]
        with serving(self,enable_local=enable_local,limit=limit,threads=threads) as server:
            # Exactly one native action per advance. No worker, recovery retry,
            # new planning, user acceptance or automatic escalation.
            for _ in range(3*(1+self.row["repairLimit"])+1):
                store,_,goal,task=self._load()
                action=mobile.runner.next_action(store,task,goal,self.row["autoReview"],self.row["repairLimit"])
                if action not in ("ready","auto_review","prepare_repair","ready_finalize"):
                    break
                if action!="ready_finalize" and len(server.used)>=limit:
                    break
                if action=="prepare_repair" and len(server.used)+2>limit:
                    break
                if action=="ready_finalize" and discrepancies(task_text.read_output(self.root,task,store)):
                    # The native decision stands. Only a real negative verdict
                    # can authorize repair. Do not complete this conflicting step.
                    break
                self.active={"ready":"author","auto_review":"review"}.get(action)
                try:
                    report=mobile.wake.advance_goal(self.config,self.row,config_path=self.enrollment)
                finally:
                    self.active=None
                if not report["actions"]:
                    break
                result,=report["actions"]
                actions.append({k:result[k] for k in ("action","state","receiptStatus") if k in result})
                if result["state"] in ("resource_waiting","requires_recheck","stale_receipt","reconciliation_required"):
                    break
        store,_,goal,task=self._load()
        state=mobile.runner.step_state(store,task)
        result=dict(goal=self.id,calls=len(server.used),actions=actions,state=state,
                    dispatches=goal["dispatchCount"],repairs=len(task.get("textAttemptHistory",[])),
                    models={k:e.name for k,e in self.engines.items()},ownerAccepted=False,
                    reviewArithmetic=self.review_arithmetic)
        if state=="accepted":
            import step_proof
            step_proof.require(store,self.root,[task])
        execution=task.get("textExecution") or {}
        if "review" in execution:
            import goal_review
            import review_receipt
            review=review_receipt.review_receipt_view(execution)
            require(review and review["reviewer"]=="menxia.1" and review["method"]=="model")
            output=task_text.read_output(self.root,task,store)
            goal_review.verify_model_review(store,self.root,task,output)
            result.update(decision=review["decision"],reviewer=review["reviewer"],familyVerified=False,
                          discrepancies=discrepancies(output))
        result["outcome"]=_outcome(state,result.get("decision"),result.get("discrepancies"))
        if result.get("decision")=="approve" and result["discrepancies"]:
            result.update(reason="arithmetic_conflict",next="已保留门下原判断和原稿。请负责人复核算式，另行授权修正稿，不要直接完成本步。")
        return result

    def attach(self):
        """Attach only the exact accepted result; no unsigned or substituted artifact."""
        import seat_files
        import step_proof
        from task_snapshot import JsonSnapshot
        from .dialogue_math import discrepancies
        store,_,_,task=self._load()
        step_proof.require(store,self.root,[task])
        run=task["textExecution"]
        vote=run["review"]
        require(vote["reviewer"]=="menxia.1" and vote["method"]=="model" and vote["approved"] is True)
        require(not discrepancies(task["result"]))
        raw=task["result"].encode()
        checksum=sha256(raw).hexdigest()
        require(checksum==run["outputDigest"]==vote["outputDigest"])
        orca_evidence.attachment(dict(kind="txt",step=0,size=len(raw),sha256=checksum,
            revision=task["revision"],outputDigest=checksum,base64=b64encode(raw).decode()),
            dict(state="accepted",revision=task["revision"],outputDigest=checksum))
        folder=seat_files.artifact_root(self.root)
        folder.mkdir(mode=0o700)
        path=folder/"result.txt"
        with os.fdopen(os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),"wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        files={path.name:dict(path=str(path),step=self.step["key"],sha256=checksum,outputDigest=checksum)}
        seat_files.validate(files,folder)
        snapshot=JsonSnapshot(self.enrollment)
        data,revision=snapshot.read()
        require(data==self.config and self.current() and self._load()[3]==task)
        data["goals"][0]["attachments"]=files
        snapshot.commit(revision,data)
        return checksum

"""Bind an owner's single request to one engineering goal from intake through ProjectHost."""
from contextlib import closing
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
from time import time_ns

from batch2_protocol import Refusal, digest
from members.studio import establish, team
from .change_proof import TRIAL_V2
from .local_author import CURRENT_VERSION
from .offline_assets import MODEL_NAMES, verify
from .office import _gate
from .orchestrator import read_json
from .project_host import ProjectHost
from .project_jobs import proposal
from .project_queue import BackgroundOrder
from .proposal_call import ACTIVE
from .request_identity import request_digest
from . import work_order

OBJECTIVE = "在受权项目副本中拟定并验证软件改动"


def configuration(engine, reviewer, calls):
    return dict(version=1, engine=verify(Path(engine))["fingerprint"],
                reviewer=digest(reviewer), files=4, calls=calls, steps=calls*5)


def validate_config(config):
    if type(config) is dict and config.get("engine")==work_order.ENGINE:
        work_order.validate_config(config)
        return
    if (type(config) is not dict or set(config) != {"version","engine","reviewer","files","calls","steps"}
            or type(config["engine"]) is not str or config["engine"] not in MODEL_NAMES
            or type(config["version"]) is not int or config["version"] != 1
            or type(config["calls"]) is not int or not 1 <= config["calls"] <= 64
            or type(config["steps"]) is not int or config["steps"] != config["calls"]*5
            or type(config["files"]) is not int or config["files"] != 4
            or not re.fullmatch("[a-f0-9]{64}",config["reviewer"])):
        raise ValueError("invalid local engineering grant")


class DevelopmentHost(ProjectHost):
    """Only a signed, bounded proposal can reach the project submission path."""

    def submit(self, plan_ref, *, request_id):
        raise Refusal("NO_DIRECT_PROJECT_PLAN")

    def submit_text(self, text, *, request_id, check_source=None, expected_remaining=None):
        if (not isinstance(text,str) or not text.strip() or len(text) > 1024
                or any(ord(c) < 32 and c not in "\n\t\r" for c in text)):
            raise ValueError("invalid goal")
        if self.changes.continuation is not None:
            raise Refusal("EXISTING_ORDERS_ONLY")
        self.changes.check()
        from .development_intake import receive
        return receive(self.changes, self.changes.body(text,request_id),check_source=check_source,
                       expected_remaining=expected_remaining)

    def scoped_policy(self, key, binding):
        active = ACTIVE.get()
        if active is not None and active.host is self:
            return active.policy(key,binding)
        return super().scoped_policy(key,binding)

    def admit(self, key, data):
        active = ACTIVE.get()
        if active is not None and active.host is self:
            return active.admit(key,data)
        return super().admit(key,data)

    def receive(self, key, order, ctx):
        active = ACTIVE.get()
        if active is not None and active.host is self:
            return active.receive(key,order,ctx)
        return super().receive(key,order,ctx)

    def _check_goal(self, goal_id):
        mandate = self.changes.mandate(goal_id)
        if (self.workbench.gdir(goal_id)/"meta.json").is_file():
            self.changes.check_meta(mandate,self.workbench.meta(goal_id))
            super()._check_goal(goal_id)

    def view(self, goal_id):
        from .development_view import show
        self._check_goal(goal_id)
        return show(self.changes,goal_id)

    def control(self, goal_id, action):
        if (self.workbench.gdir(goal_id)/"meta.json").is_file():
            return super().control(goal_id,action)
        return self.changes.queue.control(goal_id,action)


class Development(BackgroundOrder):
    def __init__(self, host, authority, engine, *, create, continuation=None):
        from .development_queue import Queue
        super().__init__(host, host.roster_ref)
        self.wb, self.engine = host.workbench, Path(engine).absolute() if engine is not None else None
        self.base = host.plan(self.ref)
        self.config = self.base["development"]
        self.commissioned = self.config["engine"] == work_order.ENGINE
        self.model = work_order.LABEL if self.commissioned else MODEL_NAMES[self.config["engine"]]
        self.registry = host.ports["C"].target.registry(host.scope["org_id"])
        self.gate = _gate(host,authority,"DEVELOPMENT_REVOKED")
        self.continuation=continuation
        if (authority.get("development") != dict(scope=host.scope, policy=self.config)
                or self.config["reviewer"] != digest(authority["reviewer"])
                or self.commissioned != (engine is None)
                or (self.commissioned and self.base["objective"]!=work_order.OBJECTIVE)
                or (not self.commissioned and self.config["engine"] != verify(self.engine)["fingerprint"])):
            raise Refusal("CHANGED_ENGINEERING_GRANT")
        reviewer = authority["reviewer"]
        self.local_text = False
        if self.commissioned:
            work_order.separate(self.config["engineer"],reviewer)
            from . import text_scope
            self.local_text = text_scope.local(self.config["engineer"],reviewer)
        if continuation is not None and (create or not self.commissioned or engine is not None
                or continuation.batch.relay != (not self.local_text)
                or continuation.batch.data/"samples"!=host.project):
            raise Refusal("EXISTING_COMMISSION_REQUIRED")
        if (set(reviewer) != {"member","instance","family","public_key"}
                or not all(isinstance(v,str) and v.strip() for v in reviewer.values())
                or not re.fullmatch("[0-9a-f]{64}", reviewer["public_key"])
                or reviewer["family"].strip().casefold().startswith("rust")
                or not self.commissioned and reviewer["family"].strip().casefold().startswith("qwen")):
            raise Refusal("INDEPENDENT_REVIEWER_REQUIRED")
        if create:
            establish(self.registry,authorize=self.check)
        self.queue = Queue(self)
        host.changes = self
        self.wb.background_order = self
        from .development_intake import recover
        recover(self)
        for path in self.wb.root.glob("g-*/approved-plan.json"):
            try:
                self.restore(path.parent.name)
            except (Refusal, OSError, KeyError, TypeError, ValueError):
                # The plan stays outside the authorized set. Do not block unrelated goals.
                logging.warning("Change %s requires reconciliation", path.parent.name)

    def check(self):
        if self.gate() is not True or self.host.check_office_grant() is not True:
            raise Refusal("DEVELOPMENT_GRANT_REQUIRED")
        return True

    def body(self,text,request):
        return dict(executionMode="development",requestId=request,text=text,project=self.ref)

    def assigned_team(self):
        self.check()
        seats = team(self.registry,include_terms=True)
        if not all(p["available"] for p in seats.values()) or len({r["holder"] for r in seats.values()}) != len(seats):
            raise Refusal("DEVELOPMENT_DUTY_VACANT")
        if self.host.trusted_reviewer["member"] in {r["holder"] for k,r in seats.items() if k != "review"}:
            raise Refusal("INDEPENDENT_REVIEWER_REQUIRED")
        if self.commissioned and self.config["engineer"]["member"] in {p["holder"] for p in seats.values()}:
            raise Refusal("EXTERNAL_WORKER_IS_NOT_A_SEAT")
        return seats

    def describe(self,body,gid,*,after_return=None):
        seats=self.assigned_team()
        if body != self.body(body["text"],body["requestId"]):
            raise Refusal("UNBOUND_REQUEST")
        record = dict(body=body, goal=gid, team=seats, at=time_ns()//1_000_000,
                      authorVersion=CURRENT_VERSION, reviewProtocol=TRIAL_V2)
        if self.commissioned:
            if self.local_text:
                from . import text_scope
                text_scope.admit(self,body["text"],after_return)
            record.update(reviewProtocol=work_order.TRIAL,authorVersion=1)
        if after_return is not None:
            if not self.commissioned:
                raise Refusal("ENGINEERING_ORDER_REQUIRED")
            record["afterReturn"]=after_return
        from .reuse_step import eligible
        comparisons = eligible(self)
        if comparisons:
            record["fileComparisons" if self.commissioned else "comparisons"] = comparisons
        return record

    def prepare(self,body,gid,*,after_return=None):
        return self.host.store("mandate",self.describe(body,gid,after_return=after_return))

    def mandate(self,gid):
        self.check()
        if not re.fullmatch(r"g-[0-9a-f]{10}",gid):
            raise KeyError(gid)
        ref = read_json(self.wb.gdir(gid)/"mandate.json")
        if not ref:
            raise KeyError(gid)
        if self.continuation is not None and self.continuation.orders.get(gid)!=ref:
            raise Refusal("OUTSIDE_CONTINUED_BATCH")
        record = self.host.resolve(ref)
        b = record["body"]
        with closing(sqlite3.connect((self.wb.root/".requests.sqlite3").as_uri()+"?mode=ro", uri=True)) as db:
            claim = db.execute("SELECT digest, goal FROM requests WHERE request=?", (b["requestId"],)).fetchone()
            pinned = db.execute("SELECT mandate FROM development_orders WHERE goal=?", (gid,)).fetchone()
            if "afterReturn" in record:
                from .owner_return import check_revision
                check_revision(db,self.wb.root,record)
        if (digest(["mandate",record]) != ref or record["goal"] != gid or pinned and pinned != (ref,)
                or self.commissioned != (record.get("reviewProtocol")==work_order.TRIAL)
                or (self.commissioned and (not pinned or record.get("authorVersion")!=1 or "comparisons" in record))
                or (not self.commissioned and "fileComparisons" in record)
                or b != self.body(b["text"],b["requestId"]) or claim != (request_digest(b),gid)):
            raise Refusal("CHANGED_DEVELOPMENT_REQUEST")
        if self.commissioned:
            try:
                work_order.file_comparisons(record)
            except ValueError:
                raise Refusal("CHANGED_DEVELOPMENT_REQUEST") from None
        return record

    def current(self,mandate,*,in_flight=False):
        gid = mandate["goal"]
        if (self.mandate(gid) != mandate or not in_flight and
                (self.queue.stopping.is_set() or os.path.lexists(self.wb.gdir(gid)/"development-paused"))):
            return False
        assigned = mandate["team"]
        now = team(self.registry, include_terms=True)
        # Display names can change. An expired term can never be renewed by
        # appointing the same person again, even at the same seat.
        return (now.keys() == assigned.keys() and all(
            seat["available"] and seat["holder"] == assigned[k]["holder"] and seat["seat"] == assigned[k]["seat"]
            and (seat["term"] == assigned[k]["term"] if "term" in assigned[k]
                 else seat["startedMs"] <= mandate["at"])
            for k,seat in now.items()))

    def allow_proposal(self,key):
        gid = key["goal_id"]
        active = ACTIVE.get()
        return (not self.commissioned and bool(re.fullmatch("proposal-[12]-[1-4]", key["unit_id"]))
                and self.queue.active == gid and active is not None and active.host is self.host
                and active.key == key and self.current(active.mandate,in_flight=active.sent))

    def allow_work(self,key,ref):
        gid = key["goal_id"]
        return (read_json(self.wb.gdir(gid)/"approved-plan.json") == ref
                and self.current(self.mandate(gid)))

    def lineage(self,mandate):
        return [self.ref, digest(["mandate", mandate]), *(x["ref"] for x in self.base["inventory"])]

    def matches(self,m):
        return True

    def check_meta(self, mandate, m):
        gid = mandate["goal"]
        ref = read_json(self.wb.gdir(gid)/"approved-plan.json")
        if (m["goalId"] != gid or m["text"] != mandate["body"]["text"].strip() or m["generation"] != 1
                or m["kernelPlan"]["objective"] != m["text"] or m["proposal"] != proposal(ref,self.host.plan(ref),gid)):
            raise Refusal("CHANGED_AUTHORIZED_CANDIDATE")

    def validate(self,m):
        mandate = self.mandate(m["goalId"])
        if not self.current(mandate):
            raise Refusal("DEVELOPMENT_TERMS_CHANGED")
        self.check_meta(mandate,m)
        plan = self.host.plan(read_json(self.wb.gdir(m["goalId"])/"approved-plan.json"))
        from .proposal_trace import audit
        audit(self,mandate,plan)
        self.validate_work(m,m["proposal"])

    def restore(self,gid):
        record = self.mandate(gid)
        ref = read_json(self.wb.gdir(gid)/"approved-plan.json")
        from .proposal_trace import audit
        audit(self,record,self.host.resolve(ref))
        self.host.register_candidate(ref)

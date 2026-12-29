"""Real Rust and SQLite. Offline fixture authority, no reviewer or user signatures."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import hashlib

from batch2_protocol import digest, Refusal, scope, VERSION
from .batch2_dispatch import call
from .batch2_local import LocalUnit, STEP
from orca.batch2_b_port import build_port
from verification.core import Candidate, Evidence, GoalVersion, Review, evaluate


class Joint(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.key = dict(org_id="o",project_id="p",goal_id="g",revision=1,unit_id="u",
                        attempt_id="1",invocation_id="i1")
        self.records, self.reads = {}, []
        self.text = "绽 · 实际交付"
        self.source = self.store("source",dict(text=self.text))
        self.metadata = dict(version=1,required=True,origin="explicit",trust="owner",domain="project",
                             digest=digest(self.records[self.source][1]),expires=4000000000,conflict=False,
                             ancestors=["parent"])
        self.open()
        db = self.ports["C"].target.registry("o")
        self.member = db.create_member("worker","engineering")["member_id"]
        db.activate_member(self.member)
        aid = db.assign_task(self.member,"p","g",unit_ref="u",authority_ref="host")["assignment_id"]
        self.assignment = self.store("assignment", dict(**self.key,assignment_id=aid,runtime_id="r",model_id="m"))
        self.contract = self.store("contract",dict(scope=scope(self.key),outputs=["result.txt"],
            clauses={"content":{"text":"materialize approved source","constraints":[]}},
            checks={"content":["sha256"]},expected_sha256=hashlib.sha256(self.text.encode()).hexdigest(),
            policy_version=1,max_chars=100,materials=[self.source,"foreign",self.source],review_required=True))

    def open(self):
        self.host = LocalUnit(self.root,authorize=lambda role,m:m["key"] == self.key,
            store=self.store, resolve=self.resolve, policy=self.policy, family=lambda x:"rust",
            authenticate=lambda kind,ref,k,obj:self.records[ref] == (kind,obj),step_cap=2)
        self.ports = self.host.assembly.ports
        self.addCleanup(self.ports["B"].target.ledger.close)

    def store(self,kind,obj):
        ref = digest([kind,obj])
        self.records[ref] = (kind,deepcopy(obj))
        return ref

    def resolve(self,ref):
        self.reads.append(ref)
        return deepcopy(self.records[ref][1])

    def policy(self,k,b):
        if k == self.key and b == self.binding():
            return dict(key=k,binding=b,epoch=1,runtime_id="r",model_id="m",expires=4000000000,
                        sources={self.source:self.metadata})

    def binding(self):
        return dict(assignment_ref=self.assignment,member_id=self.member,purpose="implementation",policy_version=1)

    def execute(self):
        return self.host.run(self.key,self.contract,self.assignment,self.member)

    def compile(self,n=100):
        return call(self.ports,self.key,"F","compile",**self.binding(),
                    material_refs=[self.source,"foreign",self.source],max_chars=n)

    def test_full_local(self):
        result = self.execute()
        self.assertEqual(result["state"],"succeeded")
        self.assertEqual(result["verdict"]["machine"],"pass")
        self.assertEqual(result["verdict"]["review"],"pending")
        self.assertFalse(result["verdict"]["deliverable"])
        self.assertEqual(result["verdict"]["acceptance"],"pending")
        self.assertNotIn("foreign",self.reads)
        self.open()
        self.assertEqual(call(self.ports,self.key,"B","lookup")["usage"],STEP)
        with self.assertRaisesRegex(Refusal,"ID_CONFLICT"):
            self.execute()
        file = self.host.folder(self.key) / "candidate" / "result.txt"
        self.assertEqual(file.read_text(),self.text)
        file.write_text("changed")
        with self.assertRaisesRegex(Refusal,"ARTIFACT_CHANGED"):
            self.host.evaluate(self.key,result["bundle"])

    def test_missing_outcome(self):
        def lost(*args):
            raise TimeoutError()
        self.ports["A"].target.deps["receive"] = lost
        with self.assertRaisesRegex(Refusal,"OUTCOME_UNKNOWN"):
            self.execute()
        self.open()
        self.assertEqual(call(self.ports,self.key,"B","lookup")["state"],"held")
        with self.assertRaisesRegex(Refusal,"ID_CONFLICT"):
            self.execute()

    def test_revoke_and_cache(self):
        ctx = self.compile()
        self.assertEqual(ctx["chars"],len(self.text))
        self.assertNotIn("foreign",self.reads)
        self.assertTrue(self.compile()["cache_hit"])
        self.assertEqual(self.reads.count(self.source),1)
        self.open()
        auth = self.store("authority",dict(kind="revoke",key=self.key,source_ref="parent"))
        revoked = call(self.ports,self.key,"F","revoke",source_ref="parent",authority_ref=auth)
        self.assertEqual(revoked["invalidated_refs"],[ctx["context_ref"]])
        self.assertFalse(call(self.ports,self.key,"F","validate",context_ref=ctx["context_ref"],
                              **self.binding())["valid"])
        with self.assertRaisesRegex(Refusal,"SOURCE_INVALID"):
            self.compile()

    def test_policy(self):
        with self.assertRaisesRegex(Refusal,"REQUIRED_TOO_LARGE"):
            self.compile(1)
        ctx = self.compile()
        for override in [dict(member_id="other"),dict(purpose="other"),dict(policy_version=2)]:
            self.assertFalse(call(self.ports,self.key,"F","validate",context_ref=ctx["context_ref"],
                                  **(self.binding() | override))["valid"])
        self.metadata["version"] = 2
        self.assertFalse(call(self.ports,self.key,"F","validate",context_ref=ctx["context_ref"],
                              **self.binding())["valid"])
        self.metadata["expires"] = 1
        with self.assertRaisesRegex(Refusal,"SOURCE_INVALID"):
            self.compile()

    def test_foreign_project_before_fetch(self):
        other = dict(self.key,project_id="q")
        r = self.ports["F"].target.handle(dict(v=VERSION,op="compile",key=other,
            data=dict(**self.binding(),material_refs=[self.source],max_chars=100)))
        self.assertEqual(r["status"],"denied")
        self.assertEqual(self.reads,[])

    def test_multi_budget(self):
        b = build_port(root=self.root/"quota",deps=dict(token_cap=100,resolve=self.resolve,
                        resource_caps={("execution","steps"):2}))
        self.addCleanup(b.ledger.close)
        def ask(op, **data):
            return b.handle(dict(v=VERSION,key=self.key,op=op,data=data))
        rows = [dict(pool_id=p,unit="tokens",amount=n) for p,n in [("execution",80),("review",40)]] + STEP
        def book():
            return ask("reserve",request_hash="a"*64,resources=rows)
        self.assertEqual(book()["status"],"denied")
        self.assertEqual(b.ledger.snapshot()["activeReserved"],0)
        rows[0]["amount"]=50
        rid = book()["data"]["reservation_id"]
        self.assertEqual(b.ledger.snapshot()["activeReserved"],90)
        rows[0]["amount"]=49
        self.assertEqual(book()["code"],"ID_CONFLICT")
        self.assertEqual(ask("mark_sending",reservation_id=rid,control_lease_id="grant",epoch=1)["status"],"ok")
        ref = self.store("receipt",dict(kind="receipt",key=self.key,request_hash="a"*64,
                                       provider_id="realistic-id",usage=rows))
        self.assertEqual(ask("settle",reservation_id=rid,receipt_ref=ref,usage=rows)["data"]["state"],"settled")
        self.assertEqual(b.ledger.snapshot()["spent"],89)
        self.assertEqual(len(ask("lookup")["data"]["usage"]),3)

    def test_no_empty_proof(self):
        g = GoalVersion(1,{"x":{}})
        for workers,ref in [((), "e"), (dict(member="a",instance="b",family="c"),None)]:
            c = Candidate("one",1,{"out":"h"},workers=(workers,) if workers else ())
            review = Review(dict(member="d",instance="e",family="f"),1,c.digest,("x",),g.clause_hashes)
            self.assertFalse(evaluate(g,c,[Evidence("x","test",ref,c.digest,True)],review)["deliverable"])

    def test_pool_floor_and_rollback(self):
        b = build_port(root=self.root/"floor",deps=dict(token_cap=100,resource_caps={("p","steps"):1}))
        self.addCleanup(b.ledger.close)
        b.ledger.configure_pools({"review":dict(reserved_floor=30,protected=True,max_tokens=40)})
        def attempt(exec_amount, review, steps):
            return b.handle(dict(v=VERSION,key=self.key,op="reserve",data=dict(request_hash="f"*64,
                resources=[dict(pool_id="execution",unit="tokens",amount=exec_amount),
                           dict(pool_id="review",unit="tokens",amount=review),
                           dict(pool_id="p",unit="steps",amount=steps)])))
        for args in [(71,10,1),(20,41,1),(70,30,2)]:
            self.assertEqual(attempt(*args)["status"],"denied")
            self.assertEqual(b.ledger.snapshot()["activeReserved"],0)
        self.assertEqual(attempt(70,30,1)["status"],"ok")
        self.assertEqual(b.ledger.snapshot()["pools"]["review"]["activeTokens"],30)

    def test_unauthenticated_review(self):
        result = self.execute()
        with self.assertRaisesRegex(Refusal,"UNVERIFIED_RECORD"):
            self.host.evaluate(self.key,result["bundle"],review_ref=self.source)

    def test_unknown_charge_holds_whole_vector(self):
        b = build_port(root=self.root/"hold",deps=dict(token_cap=100,resolve=self.resolve))
        self.addCleanup(b.ledger.close)
        rows = [dict(pool_id=p,unit="tokens",amount=40) for p in ("execution","review")]
        rid = call({"B":b},self.key,"B","reserve",request_hash="a"*64,resources=rows)["reservation_id"]
        call({"B":b},self.key,"B","mark_sending",reservation_id=rid,control_lease_id="x",epoch=1)
        rows[1]["amount"]=None
        ref = self.store("receipt",dict(kind="receipt",key=self.key,request_hash="a"*64,
                                       provider_id="unknown",usage=rows))
        res = call({"B":b},self.key,"B","settle",reservation_id=rid,receipt_ref=ref,usage=rows)
        self.assertEqual(res["state"],"held")
        self.assertEqual(b.ledger.snapshot()["pendingTokens"],80)

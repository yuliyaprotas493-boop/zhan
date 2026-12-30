"""Original manual ledger and AG-UI client, denied before inference. No model substitutes."""
from http.client import HTTPConnection
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import time
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from . import orca_local_bridge as bridge, orca_local_goal as local


REPO=Path(__file__).resolve().parents[2]


class LocalGoal(TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(sys,"path",[str(REPO/"backend/orca"),*sys.path]))
        self.enterContext(patch.dict(os.environ,HOME=str(self.home),TMPDIR=str(self.home)))
        os.environ.pop("CONSOLE_AG_UI_ROUTES_FILE",None)
        self.contract=self.home/"contract.json"
        self.doc=dict(requestId="isolated-no-model",authorizationRef="local-denial-check",
                      originalInput="只检查本机调用的授权边界。",objective="检查",boundaries="不得推理",
                      acceptance="没有发出推理",expiresAt=time()+600,maxDispatches=2,retryDelaySec=30,
                      steps=[dict(key="a",seat="hu.1",action="budget",instruction="预算",effort="min",dependsOn=[])])
        self.write(self.doc)
        # Only identities for a deliberately unavailable resource. No engines
        # are loaded and there are no successful provider responses in this suite.
        self.author=bridge.Engine(self.home/"absent",bridge.assets.CODER_FINGERPRINT)
        self.review=bridge.Engine(self.home/"absent-review",bridge.assets.FINGERPRINT)

    def write(self,data):
        self.contract.write_text(json.dumps(data))
        self.contract.chmod(0o600)

    def create(self,review=True):
        engines=dict(author=self.author)
        if review:
            engines["review"]=self.review
        return local.Goal(self.home/"trial",self.contract,engines,auto_review=review,repair_limit=int(review))

    def test_reject_nonprivate_expired_paid_external_or_multi_step_input(self):
        for extra in (dict(allowSubscription=True),dict(expiresAt=1),dict(contextFiles={}),
                      dict(images=[]),dict(steps=self.doc["steps"]*2),dict(authorizationRef=""),
                      dict(originalInput="api_key=PRIVATE_NEVER_RETURN")):
            self.write(dict(self.doc,**extra))
            with self.assertRaises(ValueError):
                local.contract_at(self.contract)
        self.write(self.doc)
        self.contract.chmod(0o644)
        with self.assertRaises(ValueError):
            self.create()
        self.assertFalse((self.home/"trial").exists())
        self.contract.chmod(0o600)
        link=self.home/"link"
        link.symlink_to(self.contract)
        with self.assertRaises(ValueError):
            local.contract_at(link)

    def test_fresh_isolated_role_bindings_and_exact_grant(self):
        from channel_tasks import BlockedError
        trial=self.create()
        store,root,goal,task=trial._load()
        self.assertTrue(trial.current())
        self.assertNotIn("textExecution",task)
        self.assertEqual(goal["dispatchCount"],0)
        self.assertEqual(task["root"],root["id"])
        self.assertEqual(store.get_task(task["id"]),task)
        self.assertNotIn("delegation",trial.row)
        self.assertEqual([s["funding"] for s in local._read(trial.root/"model-sources.json")["sources"]],["free","free"])
        seats=local._read(trial.root/"organization.json")["seats"]
        self.assertEqual(seats["hu.1"]["bindings"],[self.author.binding()])
        self.assertEqual(seats["menxia.1"]["bindings"],[self.review.binding()])
        with self.assertRaises(ValueError):
            self.create()
        with self.assertRaises(BlockedError):
            trial.attach()
        self.assertFalse((trial.root/"goal-artifacts").exists())
        # Replacing the enrollment by identical bytes must not restore a lease.
        path=trial.enrollment
        other=self.home/"replacement"
        other.write_bytes(path.read_bytes())
        other.chmod(0o600)
        os.replace(other,path)
        self.assertFalse(trial.current())
        with self.assertRaises(ValueError):
            trial._load()

    def test_no_start_without_cap_explicit_opt_in_real_engines_and_separate_roles(self):
        with self.assertRaises(ValueError):
            local.Goal(self.home/"trial",self.contract,dict(author=self.author,review=self.author),
                       auto_review=True,repair_limit=1)
        trial=self.create(False)
        for enable,limit,threads in ((False,1,4),(True,0,4),(True,9,4),(True,True,4),(True,1,0)):
            with self.assertRaises(ValueError):
                trial.run(enable_local=enable,limit=limit,threads=threads)
        with self.assertRaises((ValueError,OSError)):
            trial.run(enable_local=True,limit=1,threads=4)
        self.assertFalse((trial.root/"local-usage.jsonl").exists())
        self.assertNotIn("CONSOLE_AG_UI_ROUTES_FILE",os.environ)
        self.assertEqual(trial._load()[2]["dispatchCount"],0)
        self.write(dict(self.doc,expiresAt=1))
        self.assertFalse(trial.current())

    def test_only_pinned_local_cpu_has_longer_total_timeout(self):
        import ag_ui,model_resources
        source=dict(id="test",funding="free",quotaPool="local-cpu",adapter="ag-ui",models={"one":{}})
        route=dict(url="http://127.0.0.1:1/author",model="one",reportsModel=True,localCompute=True,funding="free")
        for edits,host,expected in (({},route,250),({"quotaPool":"cloud"},route,180),
                ({},dict(route,localCompute=False),180),({},dict(route,reportsModel=False),180),
                ({},dict(route,url="https://outside.invalid/test"),180),
                ({"funding":"metered"},dict(route,funding="metered"),180)):
            with patch.object(ag_ui,"host_route",return_value=host):
                client=ag_ui.Client(dict(source,**edits))
            self.assertEqual(client.conn.timeout,15)
            with patch.object(client,"send",side_effect=TimeoutError) as send:
                with self.assertRaises(TimeoutError):
                    model_resources._send(client,True,None,"unissued",[],{})
                send.assert_called_once_with("unissued",expected)
            client.conn.close()

    def test_ag_ui_payload_is_one_original_text_prompt_only(self):
        message=dict(id=str(uuid4()),role="user",content="说明")
        body=dict(threadId=str(uuid4()),runId=str(uuid4()),state={},tools=[],context=[],
                  forwardedProps={},messages=[message])
        def parse(payload):
            return bridge._payload(json.dumps(payload).encode())
        self.assertEqual(parse(body),(body["threadId"],body["runId"],"说明"))
        for change in (dict(runId="not-a-run"),dict(tools=[{}]),dict(context=["text"]),
                       dict(forwardedProps=dict(execute=True)),dict(messages=[message,message]),
                       dict(messages=[dict(message,role="system")]),dict(messages=[dict(message,file="x")])):
            with self.assertRaises(ValueError):
                parse(dict(body,**change))

    def test_arithmetic_evidence_is_separate_from_original_and_decision(self):
        import goal_review
        output="算式：120 - (3 * 25 + 25) = 30\n总支出：3 * 25 + 25 = 100\n结余：120 - 100 = 20"
        checksum=sha256(output.encode()).hexdigest()
        original=goal_review._render_review(dict(objective="核算"),output,checksum)
        advice=bridge._arithmetic(original)
        self.assertEqual(advice["outputDigest"],checksum)
        self.assertEqual(len(advice["discrepancies"]),1)
        normal=bridge._request("review",original,self.review.fingerprint)
        checked=bridge._request("review",original,self.review.fingerprint,arithmetic=advice)
        self.assertIn(original,normal["prompt"])
        self.assertIn(original,checked["prompt"])
        self.assertNotIn(advice["discrepancies"][0],normal["prompt"])
        self.assertIn(advice["discrepancies"][0],checked["prompt"])
        self.assertEqual(normal["schema"],checked["schema"])
        self.assertEqual(local._outcome("ready_finalize","approve",advice["discrepancies"]),"blocked")
        self.assertEqual(local._outcome("accepted","approve",advice["discrepancies"]),"blocked")
        self.assertEqual(local._outcome("accepted","approve",[]),"approved")
        self.assertEqual(local._outcome("paused","reject",[]),"rejected")
        self.assertEqual(local._outcome("paused","conditional",[]),"conditional")
        self.assertEqual(local._outcome("review_required",None,None),"awaiting_review")
        with self.assertRaises(ValueError):
            bridge._arithmetic(original.replace(checksum,"0"*64))

    def test_once_only_on_flush_failure_or_disconnected_consumer(self):
        # Transport unit only, no engine, actual accounting file or signed review.
        from types import SimpleNamespace
        for interruption in ("flush","TEXT_MESSAGE_CHUNK","RUN_FINISHED"):
            with self.subTest(interruption=interruption):
                marks=[]
                def note(entry):
                    marks.append(entry["state"])
                    if interruption=="flush":
                        raise OSError("cannot confirm flush")
                def send(event,**_):
                    marks.append(event)
                    if event==interruption:
                        raise BrokenPipeError
                server=SimpleNamespace(record=note,halt=Event())
                handler=SimpleNamespace(server=server,_frame=send)
                bridge._Handler._emit_once(handler,{},{},"传输测试")
                self.assertTrue(server.halt.is_set())
                self.assertEqual(marks[0],"generated")
                self.assertEqual(marks.count("generated"),1)
                self.assertNotIn("stopped",marks)
                self.assertEqual(len(marks),1+("flush","TEXT_MESSAGE_CHUNK","RUN_FINISHED").index(interruption))

    def test_real_native_claim_hits_loopback_but_zero_capacity_denies_inference(self):
        import mobile_goal as mobile
        trial=self.create(False)
        witness=[]
        claim=trial.claim
        def observe(role,thread,run,prompt):
            result=claim(role,thread,run,prompt)
            for invalid in ((role,str(uuid4()),run,prompt),(role,thread,str(uuid4()),prompt),
                            (role,thread,run,prompt+" "),("review",thread,run,prompt)):
                with self.assertRaises(ValueError):
                    claim(*invalid)
            witness.append(result)
            return result
        trial.claim=observe
        trial.active="author"
        with bridge._Server(("127.0.0.1",0),bridge._Handler) as server:
            server.goal,server.tokens=trial,dict(author="isolated-local")
            server.halt,server.used,server.limit=Event(),set(),0
            port=server.server_port
            path=self.home/"routes.json"
            route=dict(url=f"http://127.0.0.1:{port}/author",model=self.author.name,funding="free",
                       reportsModel=True,token=server.tokens["author"])
            path.write_text(json.dumps({self.author.source:route}))
            path.chmod(0o600)
            os.environ["CONSOLE_AG_UI_ROUTES_FILE"]=str(path)
            worker=Thread(target=server.serve_forever,args=(0.02,))
            worker.start()
            try:
                conn=HTTPConnection("127.0.0.1",port,timeout=5)
                try:
                    conn.request("POST","/author",b"{}",headers={"Content-Type":"application/json",
                                                                 "Accept":"text/event-stream"})
                    self.assertEqual(conn.getresponse().status,403)
                finally:
                    conn.close()
                self.assertFalse(witness)
                result=mobile.wake.advance_goal(trial.config,trial.row,config_path=trial.enrollment)
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(len(witness),1)
        invocation,current=witness[0]
        self.assertFalse(current())
        receipt=local._read(trial.root/"resource-receipts"/(invocation+".json"))
        self.assertEqual(receipt["state"],"needs_review")
        self.assertNotIn("output",receipt)
        self.assertFalse(server.used)
        self.assertNotIn("isolated-local",str(receipt))
        self.assertEqual(result["steps"][0]["state"],"reconciliation_required")
        self.assertFalse((trial.root/"local-usage.jsonl").exists())

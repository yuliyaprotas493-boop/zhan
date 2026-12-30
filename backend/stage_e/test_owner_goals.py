"""Admission, interruption and method boundaries. These tests do not invent a successful review."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from batch2_protocol import digest
from . import dialogue, owner_goals as goals, owner_methods as methods, personal_space
from .dialogue_store import Conflict
from .project_routes import dispatch
from .roster import bot_id
from .routes import PREFIX


def uid():
    return str(uuid4())


class OrderAdmission(TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(TemporaryDirectory()))
        self.host=personal_space.open_space(self.home,create=True)
        self.enterContext(dialogue.opened(self.host))
        self.service=self.host.dialogue
        self.service.start()
        self.assertFalse(self.api()["enabled"])
        self.service.available="单元测试的复核资源"
        self.service.alternate="单元测试的起草资源"
        self.orders=self.service.local_orders
        self.registry=self.host.ports["C"].target.registry(self.host.scope["org_id"])
        self.release=Event()
        self.launched=Event()
        def hold(folder,body,current):
            self.launched.set()
            self.release.wait(25)
        self.work=self.enterContext(patch.object(goals,"_run",side_effect=hold))
        self.addCleanup(self.release.set)

    def api(self,body=None,want=200):
        status,data,kind=dispatch(self.host,PREFIX+"/dialogue/goals",body)
        self.assertEqual((status,kind),(want,"json"),data)
        if status==200:
            self.assertIs(data["liveDispatch"],False)
            self.assertIs(data["actionAllowed"],False)
        return data

    def request(self,**kwargs):
        return dict(dict(op="start",requestId=uid(),kind="budget",text="核算本次费用",
                         maxCalls=4,revision=self.api()["revision"]),**kwargs)

    def end(self):
        self.release.set()
        self.orders.thread.join(15)
        self.assertFalse(self.orders.busy())

    def test_export_requires_a_real_accepted_source_and_never_starts_work(self):
        for req in (dict(op="propose",requestId=uid(),seal="a"*64),
                    dict(op="propose",requestId=uid(),seal="a"*64,author="hubu"),
                    dict(op="candidate",requestId=uid(),seal="a"*64),
                    dict(op="candidate",requestId=uid(),seal="a"*64,author="hubu")):
            self.api(req,409)
        self.assertFalse(self.api()["rows"])
        self.assertFalse(self.launched.is_set())
        with self.assertRaises(Conflict):
            methods.candidate({"state":"ready"},{},None,"a"*64)

    def test_reset_cannot_create_or_replay_a_preference_or_start_a_task(self):
        key=uid()
        identity=self.api()["revision"]
        token=methods.reset_seal(identity,"budget",(1,key))
        self.assertNotEqual(token,methods.reset_seal(identity,"budget",(3,key)))
        self.assertNotEqual(token,methods.reset_seal(uid(),"budget",(1,key)))
        self.assertNotEqual(token,methods.reset_seal(identity,"plan",(1,key)))
        value=dict(op="resetDefault",requestId=key,kind="budget",seal=token)
        for change in ({},{"op":"prefer"},{"kind":"misc"},{"kind":None},{"text":"unrequested"}):
            self.api(dict(value,**change),409)
        self.assertFalse(self.api()["rows"])
        self.assertFalse(self.launched.is_set())

    def test_simultaneous_submission_is_one_grant_then_no_restart_on_unresolved_result(self):
        request=self.request()
        with ThreadPoolExecutor(max_workers=5) as pool:
            rows=list(pool.map(lambda _:self.api(request)["item"],range(5)))
        self.assertTrue(self.launched.wait(2))
        self.assertEqual(len({r["id"] for r in rows}),1)
        self.assertEqual(rows[0]["state"],"running")
        self.api(dict(request,text="改动原话"),409)
        self.api(self.request(),409)
        self.end()
        row=self.api(request)["item"]
        self.assertEqual(row["state"],"interrupted")
        self.assertNotIn("seal",row)
        self.assertNotIn("method",row)
        self.assertEqual(row["meter"]["calls"],0)
        self.api(self.request(method=dict(source=row["id"],seal=digest(["unconfirmed"]))),409)
        self.assertEqual(self.work.call_count,1)

    def test_stop_never_creates_a_claim_or_unlocks_stale_approval(self):
        req=self.request()
        row=self.api(req)["item"]
        self.assertEqual(len(row["seal"]),64)
        stop=dict(op="stop",requestId=row["id"],seal=row["seal"])
        self.api(dict(stop,op="accept"),409)
        self.api(dict(stop,seal="0"*64),409)
        self.api(stop)
        self.end()
        self.assertTrue((self.orders.folder(row["id"])/"STOP").is_file())
        view=self.api(req)["item"]
        self.assertEqual(view["state"],"stopped")
        self.assertNotIn("proof",view)
        self.assertNotIn("seal",view)
        self.api(stop,409)
        self.api(dict(stop,op="withdraw"),409)
        self.api(dict(stop,op="retire"),409)

    def test_assign_from_member_profile_never_redirects_to_a_different_writer(self):
        member=bot_id("libu-li2")
        result=self.api(dict(op="member",member=member))
        self.assertEqual(result["assignment"]["kind"],"document")
        self.assertEqual(result["assignment"]["member"],member)
        self.assertNotIn("assignment",self.api(dict(op="member",member=bot_id("menxia"))))
        self.api(self.request(kind="plan",assignedTo=member),409)
        self.assertFalse(self.work.called)
        row=self.api(self.request(kind="document",assignedTo=member))["item"]
        self.assertEqual(row["team"]["author"]["id"],member)
        self.end()
        self.registry.pause_member(member)
        old=self.api(dict(op="member",member=member))
        self.assertNotIn("assignment",old)
        self.assertEqual(len(old["rows"]),1)

    def test_paused_reviewer_and_authors_cannot_be_commissioned(self):
        for kind,(seat,*_) in goals._KINDS.items():
            person=methods.participants(self.service,seat)["author"]["id"]
            self.registry.pause_member(person)
            self.api(self.request(kind=kind),409)
        self.assertEqual(self.api()["rows"],[])
        self.assertFalse(self.work.called)

    def test_pausing_reviewer_after_admission_makes_a_durable_stop(self):
        request=self.request()
        row=self.api(request)["item"]
        self.assertTrue(self.launched.wait(2))
        self.registry.pause_member(row["team"]["review"]["id"])
        self.end()
        self.assertEqual(self.api(request)["item"]["state"],"stopped")
        self.api(self.request(),409)
        self.assertEqual(self.work.call_count,1)

    def test_member_visibility_is_by_bound_identity_not_name(self):
        row=self.api(self.request())["item"]
        self.end()
        for key in ("author","review"):
            member=row["team"][key]["id"]
            visible=self.api(dict(op="member",member=member))["rows"]
            self.assertEqual([r["id"] for r in visible],[row["id"]])
        self.assertFalse(self.api(dict(op="member",member=bot_id("xingbu")))["rows"])
        self.api(dict(op="member",member="户部"),409)
        self.api(dict(op="member",member=bot_id("xingbu"),requestId=uid()),409)
        self.api(dict(op="member",member=bot_id("xingbu"),op_extra="accept"),409)

    def test_revoke_rotates_session_and_stops_before_reconciliation(self):
        req=self.request()
        self.api(req)
        previous=self.orders.session
        (self.host.root.parent/"DELIBERATIONS_REVOKED").touch()
        with self.assertRaises(Exception):
            self.service.check()
        self.assertNotEqual(previous,self.orders.session)
        self.assertTrue(self.orders.cancel.is_set())
        self.end()
        self.assertTrue((self.orders.folder(req["requestId"])/"STOP").is_file())

    def test_reject_invalid_limits_unknown_reference_and_capability_fields(self):
        args=self.request()
        for edits in (dict(maxCalls=5),dict(maxCalls=True),dict(liveDispatch=True),dict(kind="transfer"),
                      dict(method=dict(source=uid(),seal="0"*64)),dict(text="  "),
                      dict(revision=uid()),dict(method=dict(source=args["requestId"],seal="0"*64)),
                      dict(method=dict(source=uid(),seal="0"*64,text="代入旧内容"))):
            self.api(dict(args,**edits),409)
        self.assertEqual(self.api()["rows"],[])
        self.assertFalse(self.work.called)

    def test_journal_cannot_reassign_worker_or_reference(self):
        row=self.api(self.request())["item"]
        self.end()
        with self.host.deliberations._db(write=True) as db:
            record=goals._get(db,row["id"])
            self.assertEqual(record["team"]["author"]["id"],bot_id("hubu"))
            db.execute("UPDATE owner_goal_team SET source=? WHERE id=?",(uid(),row["id"]))
            with self.assertRaises(Conflict):
                goals._get(db,row["id"])


class EvidenceRules(TestCase):
    def test_pause_on_process_exit_leaves_stop_even_without_poll_timeout(self):
        with TemporaryDirectory() as path, patch.object(goals.subprocess,"Popen") as worker:
            worker.return_value.__enter__.return_value.communicate.return_value=(b"",None)
            states=iter((True,False))
            with self.assertRaises(Conflict):
                goals._run(Path(path),dict(op="start"),lambda:next(states))
            self.assertTrue((Path(path)/"STOP").is_file())

    def test_recovery_requires_a_previous_registration_or_use(self):
        # Pure eligibility fixture. No artifact, acceptance or model response is produced.
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(":memory:")) as db:
            key=uid()
            team={"author":{"id":bot_id("hubu")}}
            methods.save(db,key,team,None)
            r=dict(id=key,team=team,state="accepted",withdrawn=None)
            self.assertFalse(methods.recoverable(db,r))
            methods.save(db,uid(),team,key)
            self.assertTrue(methods.recoverable(db,r))
            for change in (dict(team=None),dict(withdrawn=1),dict(state="ready"),dict(id=uid())):
                self.assertFalse(methods.recoverable(db,dict(r,**change)))
            key=uid()
            methods.save(db,key,team,None)
            methods.registration(db,key,{"source":"test"},{})
            self.assertTrue(methods.recoverable(db,dict(r,id=key)))

    def test_preference_uses_json_and_rejects_replayed_choice(self):
        # Exercise the preference journal in isolation. No native approval is created.
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(":memory:")) as db:
            goals._setup(db)
            key=uid()
            methods.save(db,key,{},None)
            current=methods.selection(db,"budget")
            self.assertEqual((0,None),current)
            guide=dict(kind="budget",source=key,author="actor",withdrawn=None,
                       preferred=False,seal=digest(["format",list(current)]))
            choice=methods.choice_seal(guide,current)
            methods.choose(db,guide,"prefer",choice,1)
            self.assertEqual(methods.selection(db,"budget"),(1,None))
            with self.assertRaises(Conflict):
                methods.choose(db,guide,"prefer",choice,2)
            self.assertEqual(db.execute("SELECT count(*) FROM owner_goal_preference").fetchone()[0],1)

    def test_pending_candidate_is_idempotent_and_follows_source_withdrawal(self):
        import sqlite3
        import subprocess
        import sys
        from contextlib import closing
        from datetime import datetime, timedelta, timezone
        from time import time
        tool=Path(__file__).resolve().parents[2]/"scripts"/"learning_loop.py"
        doc=dict(trigger="task_done",author="hubu",fact="格式示例",lesson="分行写算式",target="待定",
                 evidence=["source.json"],scope="预算格式",expiry="来源失效即停用",source="单元测试")
        docs={"candidate.json":doc,"source.json":{"test":True}}
        with TemporaryDirectory() as tmp, closing(sqlite3.connect(":memory:")) as db:
            root=Path(tmp)
            for name,value in docs.items():
                (root/name).write_text(json.dumps(value))
            args=[sys.executable,"-IB",str(tool),"--store",str(root/"pending"),"--repo-root",tmp,
                  "propose","--json-file","candidate.json"]
            entry=json.loads(subprocess.check_output(args,cwd=root))
            row=json.loads((root/"pending"/"candidates.jsonl").read_text())
            key=uid()
            db.execute("CREATE TABLE owner_goal_team(id TEXT PRIMARY KEY, withdrawn INTEGER)")
            db.execute("INSERT INTO owner_goal_team VALUES(?,NULL)",(key,))
            for _ in range(2):
                receipt=methods.registration(db,key,row,docs)
                self.assertEqual(methods.registered_id(receipt,docs,0),entry["id"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM owner_candidates").fetchone()[0],1)
            future=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()
            for bad in (dict(row,created_at=future),dict(row,author_seat="menxia"),dict(row,extra=True)):
                with self.assertRaises(Conflict):
                    methods.registered_id((key,bad,digest([key,bad,docs])),docs,0)
            stamp=int(time()*1000)
            methods.withdraw(db,key,stamp)
            self.assertEqual(db.execute("SELECT withdrawn FROM owner_candidates").fetchone()[0],stamp)
            with self.assertRaises(Conflict):
                methods.registration(db,key,row,docs)

    def test_derive_only_format_from_two_consistent_equations(self):
        exact="总支出：3 * 25 + 25 = 100 元\n结余：120 - 100 = 20 元"
        hint=methods.pattern("budget","张先生的费用\n"+exact)
        self.assertTrue(hint)
        self.assertNotRegex(hint,r"张|\d")
        other_label="支出算式：6 * 30 = 180 元\n总支出：180 元\n结余：260 - 180 = 80 元"
        self.assertEqual(methods.pattern("budget",other_label),hint)
        step=dict(action="budget",instruction="核算 本人仅本次选用的写法，服从当前要求："+hint)
        self.assertTrue(methods.check_format(step,other_label))
        self.assertFalse(methods.check_format(step,other_label.replace("= 180","= 190")))
        self.assertFalse(methods.check_format(dict(step,instruction=hint),other_label))
        self.assertFalse(methods.check_format(dict(step,action="document"),other_label))
        self.assertTrue(goals.discrepancies(other_label.replace("= 180","= 190")))
        for other in (exact+"\n余额：120-100=30 元",exact+other_label.replace("支出算式","\n支出算式"),
                      exact.replace("20 元","30 元"),exact.replace("120 - 100","110 - 90"),
                      exact.replace("25 +","23 +"),exact.replace(" 元",""),exact.splitlines()[1]):
            self.assertIsNone(methods.pattern("budget",other),other)
        for kind,text in (("plan","1. 首先核对\n2. 最后复算"),("document","第一段文字\n\n第二段内容"),
                          ("risk_report","- 缺少附件\n- 内容不实")):
            self.assertTrue(methods.pattern(kind,text))
            self.assertIsNone(methods.pattern(kind,text.splitlines()[0]))

    def test_stopped_work_counts_observed_usage_and_unmeasured_work(self):
        with TemporaryDirectory() as home:
            folder=Path(home)
            ledger=folder/"ledger"
            ledger.mkdir(mode=0o700)
            journal=ledger/"local-usage.jsonl"
            events=[]
            for i in range(2):
                base=dict(invocation=i,role="author" if i==0 else "review",request=str(i),engine=str(i))
                events.append(dict(base,state="reserved"))
                events.append(dict(base,state="stopped",**({"counts":dict(prompt=50,completion=1)} if i==0 else {})))
            data=b"".join(json.dumps(v).encode()+b"\n" for v in events)
            journal.write_bytes(data)
            journal.chmod(0o600)
            meter=goals._meter(folder,pin=sha256(data).hexdigest())
            self.assertEqual([meter[k] for k in ("calls","measured","completed","prompt","completion")],[2,1,0,50,1])
            with self.assertRaises(Conflict):
                goals._meter(folder,pin="1"*64)
            journal.write_bytes(data+json.dumps(events[1]).encode()+b"\n")
            with self.assertRaises(Conflict):
                goals._meter(folder)

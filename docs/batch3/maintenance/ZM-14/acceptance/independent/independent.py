"""ZM-14. Disposable handoff, explicit TimeoutError only. No inference or invented receipts."""
import io
import os
import sys
import fcntl
import importlib.util
import tempfile
import unittest
from contextlib import redirect_stderr
from hashlib import sha256
from pathlib import Path
from unittest import mock

ROOT = Path('/workspace/scratch/zm14-independent')
REPO = Path('/opt/zhan-history/site-11')
assert Path(__file__).resolve().parent == ROOT
assert Path.cwd() == ROOT and sys.dont_write_bytecode
tempfile.tempdir = str(ROOT)
os.umask(0o077)
from stage_e import test_review_meter_qa as fixtures, work_order
from stage_e.work_site import Site
from verification import engineering_judgement as audit, project_review as reviews
from verification.review_sources import encode, parse

assert Path(reviews.__file__).resolve() == REPO/'backend/verification/project_review.py'
spec = importlib.util.spec_from_file_location("zm14_cli", REPO/'scripts/zhan_project.py')
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)
REFUSED = fixtures.REFUSED
altered = fixtures.altered

def sha(data):
    return sha256(data).hexdigest()

def fields(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from fields(item)
    elif isinstance(value, list):
        for item in value:
            yield from fields(item)

class Independent(unittest.TestCase):
    def setUp(self):
        self.q = q = fixtures.ReviewMeterQA()
        self.addCleanup(self.clean_fixture)
        q.setUp()
        self.f, self.a = q.case, q.args
        self.assertTrue(self.f.base.is_relative_to(ROOT))
        self.notices = q.paths(".unresolved")
        self.assignments = q.paths(".assigned")
        self.plan = q.claim/"plan.json"
        self.calls = 0

    def clean_fixture(self):
        self.assertTrue(self.q.doCleanups())

    def collect(self):
        local, remote = self.assignments
        self.assertEqual(local.read_bytes(), remote.read_bytes())
        self.options = dict(engine=self.q.engine, confirm_stopped=True,
                            plan_sha256=sha(self.plan.read_bytes()), assignment_sha256=sha(local.read_bytes()))

    def interrupted(self, *, segmented=False, in_flight=False):
        q = self.q
        plan = audit.prepare(q.trial, self.a[-1].read_text(), whole=not segmented)
        def fail(*args, **kw):
            self.calls += 1
            self.collect()
            if in_flight:
                self.deny()
            raise TimeoutError("explicit test interruption, no reply")
        with mock.patch.object(audit.local, "generate", side_effect=fail), \
             mock.patch.object(audit.local, "generate_review", side_effect=fail):
            if segmented:
                with mock.patch.object(audit, "plan_for", return_value=plan), self.assertRaises(TimeoutError):
                    reviews.adjudicate(*self.a, engine=q.engine, limit=1)
            else:
                with self.assertRaises(TimeoutError):
                    reviews.adjudicate(*self.a, engine=q.engine, limit=1)
        self.assertEqual(self.calls, 1)
        self.assertEqual(self.plan.read_bytes(), encode(plan))
        self.assertEqual({p.name for p in q.claim.iterdir()}, {"plan.json"})
        self.assertFalse(any(os.path.lexists(p) for p in self.notices))
        self.originals = {p:p.read_bytes() for p in [self.plan, *self.assignments, q.local/"review-input.json",
                          q.local/"trial.json", q.remote.with_suffix(".json"), self.f.log, self.a[-1],
                          self.f.tested/"list.tsx", self.f.tested/"view.css"]}
        self.unreleased()

    def unreleased(self):
        q = self.q
        q.no_release()
        self.assertFalse(q.result.exists())
        for s in (".assigned-addendum", ".held-addendum", ".nonconforming"):
            for p in q.paths(s):
                self.assertFalse(os.path.lexists(p), p.name)
        self.assertFalse((self.f.folder/"acceptance.json").exists())
        for suffix in ("-joint", "-addendum"):
            self.assertFalse(os.path.lexists(q.claim.with_name(q.claim.name+suffix)))

    def submit(self, a=None, **kw):
        return reviews.report_unresolved(*(self.a if a is None else a), **(self.options | kw))

    def deny(self, a=None, **kw):
        before = {p:p.read_bytes() if p.is_file() else None for p in self.notices}
        with self.assertRaises(REFUSED):
            self.submit(a=a, **kw)
        after = {p:p.read_bytes() if p.is_file() else None for p in self.notices}
        self.assertEqual(before, after)

    def valid(self, result):
        self.assertEqual((result['status'], result['decision'], result['remainingCalls']), ("unresolved","unknown",0))
        self.assertIs(type(result['remainingCalls']), int)
        self.assertEqual(result['trial'], self.a[3])
        local, remote = self.notices
        raw = local.read_bytes()
        self.assertEqual(raw, remote.read_bytes())
        doc = parse(raw)
        self.assertEqual(encode(doc),raw)
        self.assertEqual(set(doc), {"record","signature"})
        work_order.verify(self.f.reviewer.person,doc["record"],doc["signature"])
        bad = {"usage","prompt","completion","total","elapsedMs","counts","meter","receipt","results",
               "reviews","report","basis","counterexample","actualCost","actualTokens","raw"}
        self.assertFalse(bad & set(fields(doc)))
        self.assertFalse(bad & set(fields(result)))
        self.assertNotIn("decision", doc["record"])
        self.assertNotIn("TimeoutError", str(doc))
        for p, preserved in self.originals.items():
            self.assertEqual(p.read_bytes(), preserved,p.name)
        self.assertEqual({p.name for p in self.q.claim.iterdir()}, {"plan.json"})
        self.unreleased()
        return raw

    def test_01_active_then_terminated_replay_once(self):
        self.interrupted(in_flight=True)
        f = self.f
        f.queue._step(f.goal)
        initial = f.host.view(f.goal)
        self.assertNotIn("reviewUsage", initial["development"])
        self.assertEqual(Site(f.data,f.goal).pending_progress()["step"], "reviewClaimed")
        with mock.patch.object(f.reviewer,"authorize",wraps=f.reviewer.authorize) as signer:
            result = self.submit()
            original = self.valid(result)
            self.assertEqual(signer.call_count, 1)
            f.close()
            f.open()
            self.assertEqual(self.submit(),result)
            self.assertEqual(self.valid(result), original)
            self.assertEqual(signer.call_count, 1)

    def test_02_exact_confirmation_hashes_engine_and_lock(self):
        self.interrupted()
        for value in (False, 1, "true", None):
            with self.subTest(stopped=value):
                self.deny(confirm_stopped=value)
        for key in ("plan_sha256", "assignment_sha256"):
            other = "plan_sha256" if key == "assignment_sha256" else "assignment_sha256"
            for value in ("","0"*64,self.options[other],self.options[key]+"\n",self.options[key].upper(),True):
                with self.subTest(key=key, value=value):
                    self.deny(**{key:value})
        for key in self.options:
            with self.subTest(missing=key), self.assertRaises((*REFUSED,TypeError)):
                reviews.report_unresolved(*self.a, **{k:v for k,v in self.options.items() if k!=key})
        with mock.patch.object(audit.assets,"verify",return_value={"fingerprint":"0"*64}):
            self.deny()
        for path in (self.f.data,self.f.reviewer.home,self.f.tested):
            with self.subTest(directory=path.name):
                self.deny(engine=path)
        lock=os.open(self.q.engine,os.O_RDONLY|os.O_DIRECTORY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.deny()
        finally:
            os.close(lock)
        self.unreleased()

    def test_03_claims_and_materials(self):
        self.interrupted()
        f=self.f
        self.deny(a=(*self.a[:2],f.engineer,*self.a[3:]))
        self.deny(a=(*self.a[:3],"1"*64,*self.a[4:]))
        self.deny(a=(*self.a[:5],["换一种测试"],*self.a[6:]))
        other=f.base/"observation-renamed.txt"
        other.write_bytes(f.log.read_bytes())
        self.deny(a=(*self.a[:6],[other],self.a[7]))
        paths = [*self.originals, f.data/"samples"/"view.css", f.path,
                 f.folder/"trial-1.json", f.folder/"order-1.json"]
        for p in paths:
            for data in (None, b'{}'):
                with self.subTest(file=p.name, side=p.parent.name, remove=data is None), altered(p,data):
                    self.deny()
        for p in (self.plan, self.q.local/"review-input.json"):
            blob=p.read_bytes()+b'\n'
            with self.subTest(noncanonical=p.name), altered(p,blob):
                self.deny(**({"plan_sha256":sha(blob)} if p==self.plan else {}))
        left,right=self.assignments
        doc=parse(left.read_bytes())
        for blob in (encode(dict(doc,signature="0"*128)),encode(doc)+b'\n'):
            with self.subTest(changed_both=blob.endswith(b'\n')), altered(left,blob), altered(right,blob):
                self.deny(assignment_sha256=sha(blob))
        self.unreleased()

    def test_04_revocations_and_advanced(self):
        self.interrupted()
        f=self.f
        markers = [f.reviewer.home/"STOP",*(f.work/name for name in ("REVOKED","GOVERNANCE_REVOKED","DEVELOPMENT_REVOKED")),
                   f.folder/"development-paused", *(f.folder/(name+".json") for name in
                   ("development-stop","decision-1","approved-plan","meta","order-2","requested-2",
                    "proposal-2","trial-2","decision-2","revalidated-2","acceptance"))]
        for p in markers:
            with self.subTest(marker=p.name),altered(p,b'{}'):
                self.deny()
        self.unreleased()

    def test_05_journal_and_both_sides_conflicts(self):
        self.interrupted()
        q=self.q
        for n in ("1.json","2.json","complete","partial",".pending"):
            p=q.claim/n
            with self.subTest(artifact=n),altered(p,b""):
                self.deny()
                self.assertEqual(p.read_bytes(),b"")
        for s in ("-joint","-addendum"):
            p=q.claim.with_name(q.claim.name+s)
            p.mkdir()
            try:
                with self.subTest(directory=s):
                    self.deny()
            finally:
                p.rmdir()
        for s in (".assigned-joint",".assigned-addendum",".held-addendum",".nonconforming",
                  ".context",".context-final",".decision",".evidence"):
            for i,p in enumerate(q.paths(s)):
                with self.subTest(conflict=s,side=i),altered(p,b'{}'):
                    self.deny()
                    self.assertEqual(p.read_bytes(),b'{}')
                p.symlink_to("absent")
                try:
                    with self.subTest(dangling=s,side=i):
                        self.deny()
                finally:
                    p.unlink()
        self.unreleased()

    def test_06_single_segment_disallowed(self):
        self.interrupted(segmented=True)
        self.deny()
        self.unreleased()

    def test_07_crash_after_local_then_resume_once(self):
        from verification import review_trial
        self.interrupted()
        f=self.f
        local,remote=self.notices
        original=review_trial._new_file
        def break_remote(path,raw):
            if path==remote:
                raise OSError("explicitly interrupted after local persistence")
            return original(path,raw)
        with mock.patch.object(f.reviewer,"authorize",wraps=f.reviewer.authorize) as signer:
            with mock.patch.object(review_trial,"_new_file",side_effect=break_remote),self.assertRaises(OSError):
                self.submit()
            self.assertTrue(local.is_file())
            self.assertFalse(remote.exists())
            saved=local.read_bytes()
            self.assertEqual(signer.call_count,1)
            f.close()
            f.open()
            for p in (f.reviewer.home/"STOP",self.q.result,f.log,self.q.paths(".held-addendum")[1]):
                with self.subTest(changed=p.name),altered(p,b'{}'):
                    self.deny()
                    self.assertEqual(local.read_bytes(),saved)
                    self.assertFalse(remote.exists())
            self.assertEqual(self.valid(self.submit()),saved)
            self.assertEqual(signer.call_count,1)
            with altered(local,None):
                self.deny()
                self.assertFalse(local.exists())
                self.assertEqual(remote.read_bytes(),saved)
            self.assertEqual(signer.call_count,1)
            for p in self.notices:
                bad=encode(dict(parse(saved),signature="0"*128))
                for blob in (bad, saved+b"\n"):
                    with self.subTest(changed=p.name,extra=blob.endswith(b"\n")),altered(p,blob):
                        self.deny()
                        self.assertEqual(p.read_bytes(),blob)
            self.assertEqual(signer.call_count,1)

    def mutate_during_sync(self, selected):
        from verification import review_trial
        self.interrupted()
        local,remote=self.notices
        original=review_trial._new_file
        changed=selected(self)
        def mutate(path,raw):
            written=original(path,raw)
            if path==local:
                changed.write_bytes(b'changed')
            return written
        with mock.patch.object(review_trial,"_new_file",side_effect=mutate),self.assertRaises(REFUSED):
            self.submit()
        self.assertFalse(os.path.lexists(remote))
        self.assertTrue(local.is_file())
        self.assertEqual(changed.read_bytes(),b'changed')

    def test_08_revocation_before_publication(self):
        self.mutate_during_sync(lambda t:t.f.reviewer.home/"STOP")

    def test_09_new_result_before_publication(self):
        self.mutate_during_sync(lambda t:t.q.result)

    def test_10_changed_log_before_publication(self):
        self.mutate_during_sync(lambda t:t.f.log)

    def test_11_no_judgement_accounting_or_addendum(self):
        self.interrupted()
        self.valid(self.submit())
        for kw in (dict(limit=0),dict(limit=1),dict(limit=1,joint=True,token_limit=4096)):
            with self.subTest(judge=kw),self.assertRaises(REFUSED):
                reviews.adjudicate(*self.a,engine=self.q.engine,**kw)
        with self.assertRaises(REFUSED):
            reviews.account_review(*self.a,engine=self.q.engine,receipt_sha256="0"*64)
        extra=self.f.base/"extra.txt"
        extra.write_text("隔离夹具的新观察。")
        with self.assertRaises(REFUSED):
            reviews.addendum(*self.a,citations=["list.tsx:1-1"],observation=extra)
        self.assertEqual(reviews.settle(*self.a[:5]),(False,0))
        self.f.queue._step(self.f.goal)
        self.unreleased()

    def test_12_only_one_notice_survives_recovery(self):
        self.interrupted()
        self.valid(self.submit())
        q=self.q
        q.claim.rename(q.claim.with_name("partial-backup"))
        for p in (*self.assignments,q.local/"review-input.json"):
            p.unlink()
        for removed in self.notices:
            with self.subTest(missing=removed.name),altered(removed,None):
                with self.assertRaises(REFUSED):
                    reviews.adjudicate(*self.a,engine=q.engine,limit=1)
                self.assertFalse(q.claim.exists())
        self.unreleased()

    def test_13_owner_and_orders(self):
        self.interrupted()
        f=self.f
        f.queue._step(f.goal)
        prior=cli.orders(f.data)["goals"][0]["stage"]
        self.assertIn("等待",prior)
        self.valid(self.submit())
        for restart in (False,True):
            if restart:
                f.close()
                f.open()
            f.queue._step(f.goal)
            current=f.host.view(f.goal)
            dev=current["development"]
            step=Site(f.data,f.goal).pending_progress()["step"]
            stage=cli.orders(f.data)["goals"][0]["stage"]
            if not restart:
                print("owner",current["status"],current["statusLabel"],dev["phase"],dev["summary"],flush=True)
                print("orders",stage,"step",step,flush=True)
            self.assertNotIn("等待",stage)
            self.assertNotIn("等待",current["statusLabel"])
            self.assertNotIn("等待",dev["summary"])
            self.assertNotIn(step,("reviewClaimed","review","reviewReply","processing","receipt"))
            for word in ("结果","用量","未知"):
                self.assertIn(word,dev["summary"])
            for key in ("reviewUsage","insufficientReview","nonconformingReview","roundReviews"):
                self.assertNotIn(key,dev)
            self.assertFalse(current["projectDelivery"]["verified"])
            self.assertFalse(current["projectDelivery"]["accepted"])
            self.assertEqual(dev["calls"],[])
            for value in (self.a[-1].read_text(),self.f.log.read_text(),self.a[5][0],
                          self.options["assignment_sha256"],self.options["plan_sha256"],str(f.base)):
                self.assertNotIn(value,str(dev))
            self.unreleased()

    def test_14_invalid_notice_not_trusted(self):
        self.interrupted()
        self.valid(self.submit())
        f=self.f
        remote=self.notices[1]
        original=remote.read_bytes()
        bad=encode(dict(parse(original),signature="0"*128))
        for p,data in ((remote,bad),(remote,original+b'\n'),(self.assignments[1],None),
                       (self.assignments[1],b'{}'),(self.q.paths(".assigned-addendum")[1],b'{}'),
                       (self.q.paths(".evidence")[1],b'{}')):
            with self.subTest(invalid=p.name,signature=data==bad),altered(p,data):
                self.deny()
                view=f.host.view(f.goal)
                dev=view["development"]
                self.assertNotIn("unresolvedReview",dev)
                self.assertNotIn("reviewUsage",dev)
                self.assertFalse(view["projectDelivery"]["verified"])
                self.assertFalse(view["projectDelivery"]["accepted"])
        self.unreleased()

    def test_15_cli_required_flags_and_dispatch(self):
        self.interrupted()
        f=self.f
        base={"data":f.data,"goal":f.goal,"home":f.reviewer.home,"trial":self.a[3],
              "tested":f.tested,"checks":self.a[-1],"method":self.a[5][0],"log":f.log,"engine":self.q.engine,
              "plan-sha256":self.options["plan_sha256"],"assignment-sha256":self.options["assignment_sha256"],
              "confirm-stopped":None}
        def parse_cli(options):
            argv=["zhan_project.py","report-unresolved"]
            for key,val in options.items():
                argv.append("--"+key)
                if val is not None:
                    argv.append(str(val))
            with mock.patch.object(sys,"argv",argv),redirect_stderr(io.StringIO()):
                return cli.arguments()
        for key in ("plan-sha256","assignment-sha256","engine","confirm-stopped"):
            with self.subTest(missing=key),self.assertRaises((SystemExit,*REFUSED)):
                cli.run(parse_cli({k:v for k,v in base.items() if k!=key}),None)
        for opt in ({"limit":1},{"token-limit":4096},{"joint":None},{"wait":1}):
            with self.subTest(extra=opt),self.assertRaises(SystemExit):
                parse_cli(base|opt)
        self.assertFalse(any(p.exists() for p in self.notices))
        with mock.patch.object(reviews,"close_delivery",side_effect=AssertionError("unexpected delivery")), \
             mock.patch.object(reviews,"adjudicate",side_effect=AssertionError("unexpected judgement")):
            result=cli.run(parse_cli(base),None)
        self.valid(result)
        self.assertEqual(result,self.submit())

if __name__=="__main__":
    unittest.main(verbosity=2)

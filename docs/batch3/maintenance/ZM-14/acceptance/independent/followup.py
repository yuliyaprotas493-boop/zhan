"""Supplement to the untouched first run. Structured construction markers and exact factual binding."""
from independent import Independent,altered,encode,parse,sha,REFUSED,cli,mock,sys,os,unittest,io
from contextlib import redirect_stdout, redirect_stderr

class Followup(Independent):
    def test_04_revocations_and_advanced(self):
        self.interrupted()
        f=self.f
        markers = [f.reviewer.home/"STOP",*(f.work/name for name in ("REVOKED","GOVERNANCE_REVOKED","DEVELOPMENT_REVOKED")),
                   f.folder/"development-paused", *(f.folder/(name+".json") for name in
                   ("development-stop","decision-1","approved-plan","meta","order-2","requested-2",
                    "proposal-2","trial-2","decision-2","revalidated-2","acceptance"))]
        for p in markers:
            payloads=[b"{}"] if p.name!="meta.json" else [
                encode(dict(status=status,paused=False)) for status in ("running","awaiting_review","completed")]
            for payload in payloads:
                with self.subTest(marker=p.name,value=payload),altered(p,payload):
                    self.deny()
                    self.assertEqual(p.read_bytes(),payload)
        self.unreleased()

    def test_25_malformed_meta_leaves_no_artifacts(self):
        self.interrupted()
        f=self.f
        meta=f.folder/"meta.json"
        args=["zhan_project.py","report-unresolved","--data",str(f.data),"--goal",f.goal,"--home",str(f.reviewer.home),
              "--trial",self.a[3],"--tested",str(f.tested),"--checks",str(self.a[-1]),"--method",self.a[5][0],
              "--log",str(f.log),"--engine",str(self.q.engine),"--assignment-sha256",self.options["assignment_sha256"],
              "--plan-sha256",self.options["plan_sha256"],"--confirm-stopped"]
        with altered(meta,b"{}"):
            with self.assertRaises((*REFUSED,KeyError)) as api:
                self.submit()
            if type(api.exception) is KeyError:
                self.assertEqual(api.exception.args,("status",))
            print("malformed meta API",type(api.exception).__name__,str(api.exception))
            stdout=io.StringIO()
            with mock.patch.object(sys,"argv",args),mock.patch.object(cli,"boot",return_value=None),\
                 redirect_stdout(stdout),redirect_stderr(io.StringIO()),self.assertRaises(SystemExit) as failure:
                cli.main()
            self.assertFalse(stdout.getvalue())
            self.assertIsInstance(failure.exception.code,str)
            print("malformed meta CLI",failure.exception.code)
            self.assertEqual(meta.read_bytes(),b"{}")
            self.assertFalse(any(os.path.lexists(p) for p in self.notices))
            for path,raw in self.originals.items():
                self.assertEqual(path.read_bytes(),raw)
        self.unreleased()

    def test_26_exact_statement_schema_and_hash_binding(self):
        self.interrupted()
        raw=self.valid(self.submit())
        row=parse(raw)["record"]
        self.assertEqual(row,dict(protocol="zhan.review.unresolved.v1",request=sha(self.q.trial),
                                  assignment=sha(self.assignments[0].read_bytes()),
                                  plan=sha(self.plan.read_bytes()),inputs=sha((self.q.local/"review-input.json").read_bytes())))
        for path in self.notices:
            self.assertEqual(path.stat().st_nlink,1)
            self.assertEqual(path.stat().st_mode & 0o077,0)
        self.assertLess(len(raw),4096)
        self.unreleased()

if __name__=="__main__":
    methods=[name for name in Followup.__dict__ if name.startswith("test_")]
    suite=unittest.TestSuite(Followup(name) for name in sorted(methods))
    outcome=unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not outcome.wasSuccessful())

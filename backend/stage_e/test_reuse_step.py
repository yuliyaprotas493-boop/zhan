"""Control comparison and revocation. Temporary data, no signatures or model calls."""
from contextlib import closing
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal, digest
from . import reuse_step as step
from . import development_recall as source
from . import test_development as admission
from .test_development_recall import panel
from .intent_route import by_action
from .development_intake import _db


class ReuseDecision(TestCase):
    def setUp(self):
        case=self.case=admission.DevelopmentAdmission()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.manager=case.manager
        self.panel=panel()
        op, control=source._control(2,*self.panel)
        self.origin=digest("fixture")
        self.action=op
        self.hint=dict(operation=op,entry=2,controlHash=control,sourceHash=self.origin,
                       subjectHash=digest([self.origin,"标题"]))
        self.revision=self.grant("origin",1)
        self.inputs=["标题需要便于阅读",op,"标题",*self.panel]
        self.verify=self.enterContext(patch.object(step,"_verify",return_value=self.hint))

    def grant(self,name,enabled):
        goal="g-"+digest(name)[:10]
        revision=digest([name,enabled])
        rid=digest(["request",name])
        folder=step._folder(self.manager)
        folder.mkdir(exist_ok=True)
        (folder/(rid+".sig")).touch() # Inbox signal only. Verification is tested separately.
        with closing(_db(self.manager)) as db,db:
            db.execute("INSERT INTO development_reuse VALUES(?,?,?,?,?,?)",
                       (revision,digest(["previous",revision]),goal,rid,digest("grant"),enabled))
        return revision

    def mandate(self):
        status,view,_=self.case.send(text=self.inputs[0])
        self.assertEqual(status,200)
        return self.manager.mandate(view["id"])

    def choose(self,m,live=True):
        return step.options(self.manager,m,1,live=live)["compare"](*self.inputs)

    def test_order_against_stop_and_durable_read(self):
        m=self.mandate()
        self.assertEqual(m["comparisons"],[self.revision])
        self.assertIsNone(self.choose(m,False))
        entry,ref=self.choose(m)
        self.assertEqual(entry,2)
        self.assertTrue(step.used(self.manager,m,ref))
        self.assertEqual(self.verify.call_count,2)
        self.grant("origin",0)
        self.verify.side_effect=AssertionError("must not read or reuse the old project again")
        self.assertEqual(self.choose(m,False),(entry,ref))
        self.assertEqual(self.choose(m),(entry,ref))
        with self.assertRaises(Refusal):
            step.used(self.manager,m,"0"*64)
        with self.assertRaises(Refusal):
            self.choose(dict(m,at=m["at"]+1))
        other=self.case.send(text="新的标题格式",requestId="other")[1]
        self.assertNotIn("comparisons",self.manager.mandate(other["id"]))

    def test_stop_before_use_is_not_history(self):
        m=self.mandate()
        self.grant("origin",0)
        self.assertIsNone(self.choose(m))
        self.verify.assert_not_called()

    def test_two_eligible_sources_do_not_break_ties(self):
        self.grant("different",1)
        self.assertIsNone(self.choose(self.mandate()))

    def test_changed_decision_reaches_no_ledger(self):
        m=self.mandate()
        self.verify.side_effect=[self.hint,dict(self.hint,sourceHash=digest("changed"))]
        self.assertIsNone(self.choose(m))
        self.assertIsNone(self.choose(m,False))

    def test_permission_with_no_confirmation_falls_back(self):
        self.verify.side_effect=Refusal("CANDIDATE")
        self.assertIsNone(self.choose(self.mandate()))

    def test_independent_understanding_precedes_reuse_and_rework_cannot_use_it(self):
        m=self.mandate()
        decision=dict(operation=self.action,subject="标题",understanding="希望标题易读")
        calls=[]
        def infer(task,context,schema,tokens):
            calls.append(tuple(schema["properties"]))
            self.assertNotIn(self.origin,context)
            if "entry" in schema["properties"]:
                return dict(entry=schema["properties"]["entry"]["enum"][1],
                            subject="标题",understanding="希望标题易读")
            return decision
        args=(self.inputs[0],"",*self.panel,infer)
        normal,n=by_action(*args,independent=True)
        self.assertEqual(n,2)
        actual,n=by_action(*args,independent=True,**step.options(self.manager,m,1,live=True))
        self.assertEqual(n,1)
        self.assertTrue(step.used(self.manager,m,actual.pop("comparison")))
        self.assertEqual(actual,normal)
        self.assertEqual([c[0] for c in calls],["operation","understanding","operation"])
        self.assertEqual(step.options(self.manager,m,2,live=True),{})

    def test_unmatched_object_never_uses_old_choice(self):
        m=self.mandate()
        self.inputs[2]="标题需要"
        self.assertIsNone(self.choose(m))
        self.assertIsNone(self.choose(m,False))

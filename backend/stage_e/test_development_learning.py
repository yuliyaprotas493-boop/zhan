"""No inference, invented model receipts, reviewer signatures or owner acceptance."""
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import development_learning as learning
from . import test_development


class AuthorLearning(TestCase):
    def test_overruled_operation_and_discarded_edits_are_not_retained(self):
        steps = [{"operation"}, {"entry"}, {"locations"}, {"edits"}, {"edits"}]
        self.assertEqual([learning._retained(s,last=i==4,choices=steps)
                          for i,s in enumerate(steps)], [False,True,True,False,True])
        self.assertTrue(learning._retained(steps[0],last=False,choices=[steps[0],steps[2]]))

    def test_waiting_order_and_revocation_never_retain(self):
        case = test_development.DevelopmentAdmission()
        self.addCleanup(case.doCleanups)
        with patch.object(test_development, "ASSETS", None):
            case.setUp()
        with patch("stage_e.proposal_call.generate", side_effect=AssertionError("no inference")):
            code, view, _ = case.send()
            self.assertEqual(code, 200)
            host = case.host
            gid = view["goalId"]
            db = case.manager.registry
            members = [s["holder"] for s in case.manager.mandate(gid)["team"].values()]
            for revoked in (False, True):
                if revoked:
                    (case.root / "DEVELOPMENT_REVOKED").touch()
                with self.assertRaises(Refusal):
                    learning.retain(host, view, {}, lambda: self.fail("no acceptance to save"))
                self.assertEqual(learning.methods(host, view, {}), [])
                self.assertEqual(learning.methods(host, view, {"authorExperience": {"?": "?"}, "pending": False}), [])
                for member in members:
                    self.assertEqual(db.list_experiences(member, host.scope["project_id"]), [])
            self.assertFalse((host.workbench.gdir(gid) / "acceptance.json").exists())
            self.assertFalse((host.root / "units").exists())

    def test_only_final_attempt_in_order(self):
        # Unit labels alone, no fabricated receipts or verdicts.
        trace = dict(calls=[dict(unit=f"proposal-{n}-{i}") for n in (1, 2) for i in (1, 2, 3)])
        self.assertEqual(learning._passed_calls(trace, 2), trace["calls"][3:])
        self.assertEqual(learning._passed_calls(trace, 1), trace["calls"][:3])
        for attempt in (0, True, 3):
            self.assertRaises(Refusal, learning._passed_calls, trace, attempt)
        for calls in ([], trace["calls"][:3], trace["calls"][4:], trace["calls"] + trace["calls"][-1:]):
            self.assertRaises(Refusal, learning._passed_calls, dict(calls=calls), 2)

    def test_minimize_private_text_and_distinguish_work(self):
        edit = dict(path="PRIVATE-NAME", old="PRIVATE-OLD", new="PRIVATE-NEW")
        change = dict(acceptance=["PRIVATE-ACCEPTANCE"], edits=[edit], rationale="PRIVATE-DESIGN")
        outputs = [learning._method(fields, change) for fields in (
            {"entry"}, {"files"}, {"locations"}, {"locations", "acceptance"}, {"edits"})]
        for edits in ([dict(edit, new=edit["old"] + "PRIVATE")], [edit, dict(edit, path="PRIVATE-2")],
                      [edit, dict(edit, old="OTHER")]):
            outputs.append(learning._method({"edits"}, dict(change, edits=edits)))
        self.assertEqual(len(outputs), len(set(outputs)))
        self.assertNotIn("PRIVATE", "".join(outputs))
        self.assertRaises(Refusal, learning._method, {"unknown"}, change)

    def test_retraction_and_scope_changes_do_not_project(self):
        spec = dict(member_id="id", project_id="scope", model_scope="model", evidence=["ref"], method="方法")
        fields = dict(spec, correction_of=None, status="candidate")
        self.assertTrue(learning._matches(fields, spec))
        for k in spec:
            self.assertFalse(learning._matches(dict(fields, **{k:"changed"}), spec))
        for status in ("retracted", "corrected", "unknown"):
            self.assertFalse(learning._matches(dict(fields, status=status), spec))

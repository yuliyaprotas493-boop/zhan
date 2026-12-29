"""Private file orders, real Rust receipts. No signer, model or owner acceptance."""
from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import test_fixed_roster
from .member_activity import member_activity
from .project_intent import DUPLICATES, OBJECTIVE
from .roster import LEAD, WORKERS, bot_id


class OrderResponsibility(TestCase):
    def setUp(self):
        self.f = f = test_fixed_roster.FixedRoster()
        self.addCleanup(f.doCleanups)
        f.setUp()

    def test_shared_roster_and_reopening_follow_real_receipts(self):
        f = self.f
        org = f.base / "org"
        other = f.open("first", 2, organization=org)
        other.submit_text(OBJECTIVE, request_id="other")
        f.registry(other).pause_member(WORKERS[0])
        host = f.open("second", 2, organization=org, duplicates=True)
        result = host.submit_text(DUPLICATES, request_id="second")
        gid, state = result["id"], result["projectDelivery"]
        chain = state["work"]["responsibility"]
        self.assertEqual([row["id"] for row in chain["checkers"]], list(WORKERS[1:3]))
        for row in chain["checkers"]:
            profile = member_activity(host, row["id"])
            task, = profile["current"]
            self.assertEqual(task["goalId"], gid)
            self.assertEqual(row, dict(id=profile["id"], name=profile["name"], checked=task["receipts"]))
            self.assertEqual(row["checked"], 2)
        lead = member_activity(host, LEAD)
        self.assertEqual(chain["summary"], dict(id=lead["id"], name=lead["name"], done=False))
        self.assertFalse(lead["current"])
        self.assertEqual(chain["next"], "reviewInputs")
        self.assertNotIn(LEAD, [r["id"] for r in state["participants"]])
        host.close()
        reopened = f.open("second", 1, organization=org, duplicates=True)
        db = f.registry(reopened)
        with patch.object(db, "task_facts", wraps=db.task_facts) as read, patch.object(
                reopened, "review", side_effect=AssertionError("GET must not request a review")):
            self.assertEqual(reopened.view(gid)["projectDelivery"]["work"]["responsibility"], chain)
        read.assert_called_once_with(reopened.scope["project_id"], gid)
        with patch.object(reopened, "authorize_plan", side_effect=[True, False]), self.assertRaises(Refusal):
            reopened.view(gid)
        db.pause_member(LEAD)
        self.assertNotIn("responsibility", reopened.view(gid)["projectDelivery"]["work"])
        (f.base / "second-work" / "REVOKED").touch()
        with self.assertRaises(Refusal):
            reopened.view(gid)

    def test_a_public_key_and_unverified_files_do_not_count_as_approval(self):
        f = self.f
        src = f.base / "single"
        src.mkdir()
        (src / "private-source").write_bytes(b"private-input")
        host = f.open("single", 1)
        host.trusted_reviewer = dict(member="private-member", instance="private-instance",
                                     family="private-family", public_key="ab" * 32)
        host.rehearsal = host.trial_no_signer = True
        result = host.submit_text(OBJECTIVE, request_id="test-key")
        gid, state = result["id"], result["projectDelivery"]
        self.assertTrue(state["trialNoSigner"])
        chain = state["work"]["responsibility"]
        self.assertEqual(chain["review"], dict(keyConfigured=True, approvedInputs=0, approvedSummary=False))
        self.assertEqual(chain["next"], "reviewInputs")
        self.assertFalse(chain["summary"]["done"])
        self.assertEqual(len(chain["checkers"]), 1)
        for private in ("private-", "ab" * 32, "signature", "review_ref", str(f.base), gid, "gong.1"):
            self.assertNotIn(private, json.dumps(chain))
        request, = (host.root / "review-requests").glob("*.json")
        request.with_suffix(".sig").write_bytes(bytes(64))
        meta = host.workbench.meta(gid)
        self.assertFalse(meta["modelCalls"])
        self.assertEqual(host.view(gid)["projectDelivery"]["work"]["responsibility"], chain)
        self.assertEqual(host.workbench.meta(gid), meta)
        self.assertFalse(state["accepted"])
        self.assertNotIn("responsibility", host.control(gid, "pause")["projectDelivery"]["work"])

    def test_missing_or_conflicting_evidence_never_gets_credit(self):
        host = self.f.open("evidence", 1)
        gid = host.submit_text(OBJECTIVE, request_id="order")["id"]
        wb = host.workbench
        original = wb.meta(gid)
        db = self.f.registry(host)
        with patch.object(host, "raw", return_value=b"{}"):
            self.assertNotIn("responsibility", host.view(gid)["projectDelivery"]["work"])
        facts = db.task_facts(host.scope["project_id"], gid)
        for change in (dict(late=True), dict(member_id=bot_id("gongbu-1")), dict(outcome="failed"),
                       dict(assignment_id="mismatch"), dict(evidence=[])):
            with self.subTest(change=change):
                rows = deepcopy(facts)
                next(r for r in rows if r["event_type"] == "receipt").update(change)
                with patch.object(db, "task_facts", return_value=rows):
                    self.assertNotIn("responsibility", host.view(gid)["projectDelivery"]["work"])
        for case in ("unsigned", "copy", "candidate", "actor", "settlement", "unknown", "failed"):
            with self.subTest(case=case):
                meta = deepcopy(original)
                data = meta["delegation"]
                rec = data["history"][0]
                uid = rec["unit_id"]
                if case == "unsigned":
                    del data["pending"][uid]
                    rec.update(phase="reviewed", review=dict(approved=True, invocation_id=rec["invocation_id"],
                               artifact_digest=rec["artifact_digest"], reviewer_id="untrusted"))
                elif case == "copy":
                    data["history"].append(rec)
                elif case == "candidate":
                    rec["lease"]["appointment"]["member_id"] = bot_id("gongbu-1")
                elif case == "actor":
                    meta["receipts"][uid]["performedBy"] = WORKERS[1]
                elif case == "settlement":
                    rec["settled"] = False
                elif case == "unknown":
                    meta["status"] = "needs_reconcile"
                else:
                    meta["receipts"][uid]["status"] = "failed"
                with patch.object(wb, "meta", return_value=meta):
                    self.assertNotIn("responsibility", host.view(gid)["projectDelivery"]["work"])
        self.assertEqual(wb.meta(gid), original)

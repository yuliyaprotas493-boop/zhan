"""12 项强制正反例（隔离样本、本地替身标明，不调付费模型）。"""
import unittest

from verification.core import Candidate, DeliveryLedger, Evidence, GoalVersion, Review, evaluate

W = ({"member": "工部甲", "instance": "inst-1", "family": "famA"},)
R = {"member": "刑部乙", "instance": "inst-9", "family": "famB"}


def goal():
    return GoalVersion(1, {"c1": {"text": "做A", "constraints": ["不删旧"]},
                           "c2": {"text": "做B", "constraints": []}})


def cand(g, **kw):
    d = dict(cid="cand1", goal_version=g.version, artifacts={"a.py": "h1"}, workers=W)
    d.update(kw)
    return Candidate(**d)


def ev(g, c):
    return [Evidence(cid, "test", f"receipt-{cid}", c.digest, True) for cid in g.clauses]


def rev(g, c, **kw):
    d = dict(reviewer=R, goal_version=g.version, candidate_digest=c.digest,
             covered=tuple(g.clauses), clause_hashes=g.clause_hashes)
    d.update(kw)
    return Review(**d)


class Batch2D(unittest.TestCase):
    def test01_self_claim_no_artifact(self):
        g = goal(); c = cand(g, artifacts={}, claimed_complete=True)
        v = evaluate(g, c, [], rev(g, c))
        self.assertFalse(v["deliverable"]); self.assertTrue(any(f["reason"] == "no_artifacts" for f in v["failures"]))

    def test02_missing_test_evidence(self):
        g = goal(); c = cand(g)
        v = evaluate(g, c, ev(g, c)[:1], rev(g, c))
        self.assertFalse(v["machine_checked"])
        self.assertTrue(any(f["clause"] == "c2" for f in v["failures"]))

    def test03_old_version_review(self):
        g = goal(); c = cand(g); r = rev(g, c)
        g2 = g.revise({"c1": {"text": "做A改", "constraints": ["不删旧"]}})
        v = evaluate(g2, c, ev(g2, c), r)
        self.assertFalse(v["deliverable"])
        self.assertTrue(any("c1" in f["reason"] for f in v["failures"]))

    def test04_candidate_changed_after_review(self):
        g = goal(); c = cand(g); r = rev(g, c)
        c2 = cand(g, artifacts={"a.py": "h2"})
        v = evaluate(g, c2, ev(g, c2), r)
        self.assertFalse(v["deliverable"])
        self.assertTrue(any(f["reason"] == "candidate_changed_after_review" for f in v["failures"]))

    def test05_partial_revision_keeps_unaffected(self):
        g = goal(); c = cand(g); r = rev(g, c)
        g2 = g.revise({"c2": {"text": "做B改", "constraints": []}})
        v = evaluate(g2, c, ev(g2, c), r)
        reasons = " ".join(f["reason"] for f in v["failures"])
        self.assertIn("c2", reasons); self.assertNotIn("c1", reasons.split("incomplete:")[-1])

    def test06_reviewer_participated_renamed(self):
        g = goal(); c = cand(g)
        r = rev(g, c, reviewer={"member": "工部甲", "instance": "inst-new", "family": "famB"})
        v = evaluate(g, c, ev(g, c), r)
        self.assertFalse(v["independence"]["member_independent"]); self.assertFalse(v["deliverable"])

    def test07_same_family_fake_cross(self):
        g = goal(); c = cand(g)
        r = rev(g, c, reviewer={"member": "乙", "instance": "i9", "family": "famA"})
        v = evaluate(g, c, ev(g, c), r)
        self.assertIn("awaiting_cross_family_review", v["pending"]); self.assertFalse(v["deliverable"])

    def test08_done_no_review(self):
        g = goal(); c = cand(g)
        v = evaluate(g, c, ev(g, c), None)
        self.assertTrue(v["machine_checked"]); self.assertFalse(v["independently_reviewed"])

    def test09_reviewed_no_user_sign(self):
        g = goal(); c = cand(g)
        v = evaluate(g, c, ev(g, c), rev(g, c))
        self.assertTrue(v["deliverable"]); self.assertFalse(v["user_signed"])

    def test10_oversize_candidate(self):
        g = GoalVersion(1, {f"c{i}": {"text": "x", "constraints": []} for i in range(60)})
        c = cand(g); v = evaluate(g, c, ev(g, c), rev(g, c))
        self.assertTrue(any("capacity" in p for p in v["pending"])); self.assertFalse(v["deliverable"])

    def test11_correct_candidate_released(self):
        g = goal(); c = cand(g)
        v = evaluate(g, c, ev(g, c), rev(g, c), user_signed=True)
        self.assertTrue(v["machine_checked"] and v["independently_reviewed"]
                        and v["deliverable"] and v["user_signed"])

    def test12_repeat_no_redeliver_and_substitute(self):
        g = goal(); c = cand(g); led = DeliveryLedger()
        v = evaluate(g, c, ev(g, c), rev(g, c))
        self.assertTrue(led.deliver(v)["delivered"])
        self.assertTrue(led.deliver(v)["duplicate"])
        vs = evaluate(g, c, ev(g, c), rev(g, c, substitute=True))
        self.assertIn("substitute_review_not_cross_family", vs["pending"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

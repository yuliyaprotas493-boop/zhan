"""Temporary C experience facts and control syntax only. No model, trial signatures or acceptance."""
from contextlib import closing
from unittest import TestCase, mock

from batch2_protocol import Refusal, digest
from members.fixtures_c import MemberFixture
from . import development_recall as recall
from . import test_development as admission
from .interaction_map import controls


def panel(other="补充说明"):
    files = {"private.tsx": ('<input type="search" value={query} />\n'
                             '<textarea value={title} placeholder="标题" />\n'
                             f'<textarea value={{more}} placeholder="{other}" />\n')}
    paths = {1: "private.tsx"}
    return controls(paths, files), paths, files


class ComparisonTests(TestCase):
    def setUp(self):
        self.panel = panel()
        self.action, seal = recall._control(2, *self.panel)
        self.hint = dict(entry=2, operation=self.action, controlHash=seal,
                         subjectHash=digest([digest("test fixture"), "标题"]), sourceHash=digest("test fixture"))

    def test_only_same_object_action_and_full_baseline(self):
        args = (self.hint, "希望标题分行显示", self.action, "标题")
        self.assertEqual(recall.match(*args, *self.panel), 2)
        for wish, action, subject in (("继续编辑", self.action, "标题"), ("找标题", "按线索检索已有内容", "标题"),
                                      ("希望标题分行", self.action, "题"), ("没指定", self.action, "")):
            self.assertEqual(recall.match(self.hint, wish, action, subject, *self.panel), 0)
        self.assertEqual(recall.match(*args, *panel("补充意见")), 0)
        for change in (dict(sourceHash=""), dict(sourceHash="a"*64), dict(entry=True), dict(entry=3),
                       dict(controlHash=digest("replacement")), dict(extra="private text")):
            self.assertEqual(recall.match(dict(self.hint, **change), *args[1:], *self.panel), 0)

    def test_single_operation_or_ambiguous_entries_do_not_save_a_step(self):
        # The search operation already has only one choice.
        self.assertRaises(Refusal, recall._control, 1, *self.panel)
        rows, paths, files = panel("另一个标题")
        _, seal = recall._control(2, rows, paths, files)
        self.assertEqual(recall.match(dict(self.hint, controlHash=seal), "标题分行", self.action,
                                      "标题", rows, paths, files), 0)
        files[paths[1]] = files[paths[1]].replace('more', 'title').replace('另一个标题', '标题')
        self.assertRaises(Refusal, recall._control, 2, controls(paths, files), paths, files)

    def test_requires_explicit_permission_and_matching_rehearsal(self):
        case = admission.DevelopmentAdmission()
        self.addCleanup(case.doCleanups)
        with mock.patch.object(admission, "ASSETS", None):
            case.setUp()
        gid = case.send()[1]["id"]
        manager = case.manager
        recall._guard(manager, lambda: True)
        with mock.patch.object(manager, "mandate", side_effect=AssertionError("read without grant")):
            for value in (False, None, 1):
                self.assertRaises(Refusal, recall.projection, manager, gid, "experience", authorize=lambda: value)
            with mock.patch.object(case.host, "rehearsal", True):
                self.assertRaises(Refusal, recall.projection, manager, gid, "experience", authorize=lambda: True)
            with mock.patch.object(manager.wb, "trial", object(), create=True):
                self.assertRaises(Refusal, recall.projection, manager, gid, "experience", authorize=lambda: True)
        # An order without a signed, accepted source is insufficient.
        self.assertRaises(Refusal, recall.projection, manager, gid, "experience", authorize=lambda: True)
        (case.root/"DEVELOPMENT_REVOKED").touch()
        self.assertRaises(Refusal, recall._guard, manager, lambda: True)


class ConfirmationTests(MemberFixture):
    def setUp(self):
        super().setUp()
        author = self.member("作者")
        reviewer = self.member("独立审查员")
        self.reviewer = reviewer["member_id"]
        self.review = self.assignment(reviewer, scope=("read", "review"))
        fact = self.receipt_fact(self.assignment(author), "original", runtime_id="runtime", model_id="model-a")
        self.spec = dict(member_id=author["member_id"], project_id="project-a", method="核对入口",
                         applies_to=["local.code.proposal", "proposal.decision"], model_scope="model-a",
                         conditions="同一项目", counterexamples="输入已改变", outcome="useful",
                         evidence=fact["evidence"])
        self.eid = self.store.propose_experience(**self.spec)["experience_id"]

    def test_candidate_confirm_and_withdraw(self):
        args = (self.store, "goal-a", self.eid, self.spec)
        self.assertRaises(Refusal, recall._confirmed, *args)
        target = self.store.experience_review_target(self.eid)
        review = self.reviewer_fact(self.review, **target)
        self.store.review_experience(self.eid, self.reviewer, decision="confirm", review_fact_id=review["fact_id"])
        stamp = recall._confirmed(*args)
        self.assertRegex(stamp, "^[0-9a-f]{64}$")
        self.assertEqual(stamp, recall._confirmed(*args))
        self.assertRaises(Refusal, recall._confirmed, self.store, "goal-b", self.eid, self.spec)
        for change in (dict(member_id="another"), dict(project_id="project-b"), dict(model_scope="model-b"),
                       dict(method="替换旧方法"), dict(applies_to=["proposal.engineering"])):
            self.assertRaises(Refusal, recall._confirmed, *args[:3], dict(self.spec, **change))
        ref = "independent-review://goal-a/withdraw"
        withdrawal = self.store.record_review(self.review["assignment_id"], project_id="project-a", goal_ref="goal-a",
            unit_ref="unit-a", verdict="rejected", source_ref=ref, evidence=self.evidence(ref), **target)
        self.store.retract_experience(self.eid, self.reviewer, review_fact_id=withdrawal["fact_id"], reason_ref="withdraw-review")
        self.assertRaises(Refusal, recall._confirmed, *args)

    def test_status_alone_is_not_confirmation(self):
        with closing(self.store._connect()) as db:
            db.execute("UPDATE experiences SET status='confirmed' WHERE experience_id=?", (self.eid,))
        self.assertRaises(Refusal, recall._confirmed, self.store, "goal-a", self.eid, self.spec)

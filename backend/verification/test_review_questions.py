"""Question scope is an independent, opt-in rehearsal appointment. No private key."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from time import time
from unittest import TestCase

from batch2_protocol import Refusal
from stage_e.auto_flow import AutoFlow
from stage_e.local_project import _publish, open_project
from stage_e.project_intent import confirm, preview
from stage_e.project_routes import PREFIX, dispatch
from . import test_review_live as fixture
from .review_mandate import (FAMILY, QUESTION_FAMILY, QUESTION_SCOPE, appointment, declared_objective,
                              reference, select)
from .review_sources import DUPLICATES, INVENTORY, Mismatch, parse


class Questions(TestCase):
    setUp = fixture.Live.setUp
    check = fixture.Live.check

    def reserve(self, questions=True):
        self.work, self.org = self.root/"work", self.root/"organization"
        self.project.rename(self.root/"samples")
        self.project = self.root/"samples"
        for name in ["甲", "乙", "丙"]:
            (self.project/name).write_text("乙" if name!="丙" else name)
        host = self.host = self.enterContext(closing(open_project(self.work, self.project, INVENTORY,
            duplicates=True, handover_check=True, organization=self.org)))
        public = parse((Path(__file__).resolve().parents[2] / "docs/batch3/round8/evidence/review/r8reviewer.json").read_bytes())
        public["family"] = QUESTION_FAMILY if questions else FAMILY + ".duplicates"
        host.trusted_reviewer = public
        host.mandated_objective = declared_objective(public)
        host.review_questions = questions
        host.rehearsal, host.approved_objective = True, INVENTORY
        host.auto_flow = AutoFlow(host, lambda *_: None)
        _publish(self.work / "authority.json", dict(rehearsal=True, reviewer=public))
        return appointment(self.root, reference(self.project), public, "questions" if questions else "duplicates",
                           int(time())+90)

    def test_independent_live_packet_accepts_only_a_whole_batch(self):
        grant = self.reserve()
        code, listing, _ = dispatch(self.host, PREFIX+"/workspaces")
        self.assertEqual((code, listing["reviewQuestions"], listing["remainingObjectives"]), (200, True, [DUPLICATES]))
        text = "这三份文件里有没有内容一模一样的？给我指出来就行，别删。"
        for unmet in (INVENTORY, "请生成项目文件校验清单", "准备交接，帮我核对这些文件",
                      text.replace("三", "两"), text+"发给我朋友。"):
            with self.subTest(unmet=unmet), self.assertRaises(Refusal):
                preview(self.host, unmet)
        p, ref = preview(self.host, text)
        with self.assertRaises(Refusal):
            self.host._submit_plan(ref, self.host.plan(ref), "wrong", original=text+"删掉相同的。")
        self.assertFalse(self.host.workbench.list_goals())
        view = confirm(self.host, dict(text=text, requestId="once", confirmation=p["confirmation"]))
        self.assertEqual(view["status"], "awaiting_review")
        packet = self.check()
        self.assertIs(packet["goals"][0]["paraphrased"], True)
        self.assertEqual(packet["authorization"]["wording"], QUESTION_SCOPE)
        self.assertNotIn(text, str(packet))
        binding, ids, final = select(packet, grant)
        self.assertEqual((binding["goal"], len(ids), final), (view["id"], 3, False))
        self.assertFalse(list((self.work/"private/review-requests").glob("*.sig")))
        changed = deepcopy(packet)
        changed["goals"][0]["original"] = "1"*64
        with self.assertRaises(Mismatch):
            select(changed, grant, binding)
        changed = deepcopy(packet)
        del changed["authorization"]["wording"]
        with self.assertRaises(Mismatch):
            select(changed, grant)
        old = dict(grant, reviewer=dict(grant["reviewer"], family=FAMILY+".duplicates"))
        del old["wording"]
        for item in (packet, changed):
            with self.assertRaises(Mismatch):
                select(item, old)

    def test_exact_reviewer_does_not_inherit_the_new_rule(self):
        grant = self.reserve(False)
        with self.assertRaises(Refusal):
            preview(self.host, "这些文件中有没有内容相同的？")
        with self.assertRaises(Mismatch):
            appointment(self.root, grant["originals"], grant["reviewer"], "questions", grant["expires"])
        code, body, _ = dispatch(self.host, PREFIX+"/workspaces")
        self.assertEqual(code, 200)
        self.assertNotIn("reviewQuestions", body)
        self.assertEqual(body["reviewObjective"], DUPLICATES)
        self.host.submit_text(DUPLICATES, request_id="canonical")
        self.assertEqual(len(select(self.check(), grant)[1]), 3)

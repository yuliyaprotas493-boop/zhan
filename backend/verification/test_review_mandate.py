"""No approval keys. Exercise a live, unsigned order, independent originals and refusals."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from unittest import TestCase

from batch2_protocol import Refusal
from stage_e.project_intent import match_objective
from stage_e.project_routes import PREFIX, dispatch
from . import test_review_live as fixture
from .review_mandate import (FAMILY, OBJECTIVES, appointment, declared_objective,
                              payload, reference, select, wave)
from .review_sources import HANDOVER, INVENTORY, Mismatch


class Mandate(TestCase):
    setUp = fixture.Live.setUp
    start = fixture.Live.start
    check = fixture.Live.check
    reject = fixture.Live.reject

    def issue(self):
        self.project.rename(self.root / "samples")
        self.project, self.work = self.root / "samples", self.root / "work"
        self.start(HANDOVER, shared=True)
        before = self.root / "reference"
        before.mkdir()
        for name in ("甲.txt", "乙.txt"):
            (before / name).write_bytes(b"x")
        self.mandate = appointment(self.root, reference(before), self.host.trusted_reviewer,
                                   "handover", int(time()) + 120)
        self.packet = self.check()
        self.inbox = self.work / "private/review-requests"
        return select(self.packet, self.mandate)

    def test_first_wave_is_exact_and_unsigned(self):
        bound, refs, final = self.issue()
        self.assertEqual(bound["goal"], self.gid)
        self.assertFalse(final)
        self.assertEqual(len(refs), 2)
        self.assertEqual(select(self.check(), self.mandate, bound), (bound, refs, False))
        for rid in refs:
            self.assertEqual(payload(self.inbox, rid, self.mandate, bound), (self.inbox/(rid+".json")).read_bytes())
        self.assertFalse(list(self.inbox.glob("*.sig")))
        self.assertFalse((self.meta.parent/"acceptance.json").exists())

    def test_target_role_scope_and_term(self):
        bound, refs, _ = self.issue()
        for change in (dict(rehearsal=False), dict(expires=int(time())), dict(projectId="other"),
                       dict(source="other"), dict(objective=INVENTORY), dict(originals=[]),
                       dict(reviewer=dict(self.mandate["reviewer"], public_key="ab"*32))):
            with self.subTest(change=list(change)), self.assertRaises(Mismatch):
                select(self.packet, dict(self.mandate, **change))
        for field in bound:
            with self.subTest(field=field), self.assertRaises(Mismatch):
                select(self.packet, self.mandate, dict(bound, **{field:"other"}))
        with self.assertRaises(Mismatch):
            payload(self.inbox, refs[0], self.mandate, dict(bound, goal="other"))
        changed = dict(self.mandate["reviewer"], member="other")
        with self.assertRaises(Mismatch):
            payload(self.inbox, refs[0], dict(self.mandate, reviewer=changed), bound)
        path = self.inbox/(refs[0]+".json")
        path.write_bytes(path.read_bytes()+b" ")
        with self.assertRaises(Mismatch):
            payload(self.inbox, refs[0], self.mandate, bound)

    def test_exact_goal_and_receipts(self):
        self.issue()
        for mutation in (
            lambda p: p.update(rehearsal=False),
            lambda p: p.update(recomputed=False),
            lambda p: p["goals"].append(p["goals"][0]),
            lambda p: p["goals"][0].update(paraphrased=True),
            lambda p: p["goals"][0]["units"].pop(),
            lambda p: p["goals"][0]["units"][0]["versions"][0].update(signature="已退回"),
            lambda p: p["authorization"]["inventory"][0].update(sha256="12"*32),
            lambda p: p["settlement"].update(tokens=1),
            lambda p: p["settlement"].update(settled=1),
            lambda p: p["settlement"].update(unknown=1),
            lambda p: p["settlement"].update(conflicts=1),
            lambda p: p["settlement"]["entries"][1].update(receipt="34"*32),
        ):
            packet = deepcopy(self.packet)
            mutation(packet)
            with self.assertRaises(Mismatch):
                select(packet, self.mandate)
        self.packet["goals"][0]["units"][1]["versions"][0].update(current=False)
        with self.assertRaises(Mismatch):
            select(self.packet, self.mandate)

    def test_limited_offer_cannot_consume_another_order(self):
        self.issue()
        self.host.mandated_objective = HANDOVER
        self.assertIsNone(match_objective(self.host, INVENTORY))
        self.assertIsNone(match_objective(self.host, "请"+HANDOVER))
        self.assertEqual(match_objective(self.host, HANDOVER), HANDOVER)
        with self.assertRaises(Refusal) as caught:
            self.host.submit_text(INVENTORY, request_id="second")
        self.assertIn("UNAUTHORIZED_PLAN", str(caught.exception))
        self.host.auto_flow = True
        code, data, _ = dispatch(self.host, PREFIX+"/workspaces")
        self.assertEqual((code, data["reviewObjective"], data["remainingObjectives"]), (200, HANDOVER, []))
        self.assertEqual(len(self.check()["goals"]), 1)

    def test_wave_dependency_order(self):
        # State-machine inputs only. No signing code, evidence or host is involved.
        def state(n, kind, current, pending):
            return dict(wave=kind, request=f"{n:064x}", current=current,
                        signature="未签署" if pending else "现有签名有效")
        files = [dict(unit=f"file-{i}", versions=[state(i,"文件初审",False,False)]) for i in (1,2)]
        summary = state(3, "汇总", True, True)
        units = [dict(unit="index", versions=[summary]), *files]
        self.assertEqual(wave(units,2), ([summary["request"]],False))
        files[0]["versions"][0]["signature"] = "未签署"
        with self.assertRaises(Mismatch):
            wave(units,2)
        files[0]["versions"][0]["signature"] = "现有签名有效"
        files[0]["versions"].append(state(4,"历史更新",True,True))
        with self.assertRaises(Mismatch):
            wave(units,2)
        summary["signature"] = "现有签名有效"
        self.assertEqual(wave(units,2), ([],False))
        files[1]["versions"].append(state(5,"历史更新",True,True))
        self.assertEqual(wave(units,2), ([f"{4:064x}",f"{5:064x}"],True))
        files[1]["versions"][-1]["current"] = False
        with self.assertRaises(Mismatch):
            wave(units,2)

    def test_links_and_hidden_materials(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(Mismatch):
                reference(root)
            file = root/"one"
            file.write_text("一个样例")
            for name in (".tmp", "node_modules", "a\\b"):
                extra = root / name
                extra.touch()
                with self.assertRaises(Mismatch):
                    reference(root)
                extra.unlink()
            link = root/"two"
            link.symlink_to(file)
            with self.assertRaises(Mismatch):
                reference(root)
            link.unlink()
            link.hardlink_to(file)
            with self.assertRaises(Mismatch):
                reference(root)

    def test_unrecognized_public_declaration(self):
        for kind, name in OBJECTIVES.items():
            self.assertEqual(declared_objective(dict(family=FAMILY+"."+kind)), name)
        for name in (FAMILY, FAMILY+".all", FAMILY+".inventory.other"):
            with self.assertRaises(Mismatch):
                declared_objective(dict(family=name))
        self.assertIsNone(declared_objective(dict(family="other")))

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from .constitution import constitution, OFFICE
from .store import MemberStore, MemberError


class Succession(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.store = MemberStore(root / "registry.sqlite3")
        self.seat = constitution(self.store, initialize=True)["seats"][1]

    def test_succession(self):
        db = self.store
        sid, founder = self.seat["id"], self.seat["founder"]
        db.activate_member(founder)
        with self.assertRaises(MemberError):
            db.appoint(founder, sid, "project", authority_ref="fixture", scope=["read"])
        assign = db.assign_task(founder, "project", "goal", authority_ref="fixture", scope=["read"])
        self.assertIsNone(constitution(db)["seats"][1]["incumbent"])
        db.end_assignment(assign["assignment_id"], reason_ref="fixture")
        first = db.appoint(founder, sid, OFFICE, authority_ref="fixture", scope=["read"])
        self.assertEqual(constitution(db)["seats"][1]["incumbent"], "总架构师")
        db.retire_member(founder)
        self.assertIsNone(constitution(db)["seats"][1]["incumbent"])
        successor = db.create_member("接任者", "测试")["member_id"]
        db.activate_member(successor)
        db.appoint(successor, sid, OFFICE, authority_ref="fixture", scope=["read"])
        data = constitution(MemberStore(db.path), initialize=True)["seats"][1]
        self.assertEqual((data["incumbent"], data["founder"], data["status"]), ("接任者", founder, "retired"))
        self.assertEqual(db.get_assignment(first["assignment_id"])["status"], "revoked")

    def test_guard_against_silent_change(self):
        from unittest.mock import patch
        with patch("members.constitution.POLICY", "changed"):
            with self.assertRaises(MemberError):
                constitution(self.store, initialize=True)
        self.assertEqual(constitution(self.store)["seats"][1], self.seat)

    def test_review_independence_and_no_implicit_execution(self):
        db = self.store
        mid = self.seat["founder"]
        db.activate_member(mid)
        with self.assertRaises(MemberError):
            db.appoint(mid, "core.engineering", OFFICE, authority_ref="fixture")
        for first, second in (("core.engineering", "core.review"), ("core.review", "core.engineering")):
            row = db.appoint(mid, first, OFFICE, authority_ref="fixture", scope=["read"])
            with self.assertRaises(MemberError):
                db.appoint(mid, second, OFFICE, authority_ref="fixture", scope=["read"])
            db.end_assignment(row["assignment_id"], reason_ref="fixture")

    def test_cross_project_separation(self):
        db = self.store
        mid = self.seat["founder"]
        db.activate_member(mid)
        def appoint():
            return db.appoint(mid, "core.review", OFFICE, authority_ref="fixture", scope=["read"])
        for right in ("execute", "write", "handoff"):
            task = db.assign_task(mid, "p1", "g1", authority_ref="fixture", scope=[right])
            with self.assertRaises(MemberError):
                appoint()
            db.end_assignment(task["assignment_id"], reason_ref="fixture")
        appoint()
        for right in ("execute", "write", "handoff"):
            with self.assertRaises(MemberError):
                db.assign_task(mid, "p2", "g2", authority_ref="fixture", scope=[right])
        db.assign_task(mid, "p2", "g2", authority_ref="fixture", scope=["read"])

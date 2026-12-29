"""Real temporary roster, seats and task assignments. No generated receipt, model or signature."""
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal, digest
from members.constitution import OFFICE
from members.office import change_office, office
from members.studio import establish, team
from . import test_fixed_roster
from .member_activity import _purpose, member_activity
from .roster import WORKERS, bot_id, project_members, public_ids


class DevelopmentMember(TestCase):
    def setUp(self):
        f = test_fixed_roster.FixedRoster()
        f.setUp()
        self.addCleanup(f.doCleanups)
        host = self.host = f.open("project", 2)
        self.db = f.registry(host)
        establish(self.db, authorize=lambda: True)
        self.seats = team(self.db)
        self.gid = "g-0123456789"
        self.goal = host.workbench.gdir(self.gid)
        self.goal.mkdir()
        self.mandate = dict(team=self.seats, goal=self.gid, body=dict(text="private-wish"))
        (self.goal / "mandate.json").write_text(json.dumps(digest(self.mandate)))
        host.changes = SimpleNamespace(mandate=lambda gid: self.mandate, check=lambda: True)
        self.enterContext(patch.object(host, "_check_goal", side_effect=lambda gid: self.assertEqual(gid, self.gid)))
        self.bindings = []
        self.enterContext(patch("stage_e.member_activity._calls", return_value=self.bindings))

    def change(self, role, action, **params):
        mid = self.seats[role]["holder"]
        command = dict(action=action, version=office(self.db, mid)["version"],
                       requestId=action + "-" + role, **params)
        change_office(self.db, mid, command, authorize=lambda: True)

    def assigned(self, role):
        mid = self.seats[role]["holder"]
        unit = f"proposal-1-{len(self.bindings)+1}"
        self.db.assign_task(mid, self.host.scope["project_id"], self.gid,
                            unit_ref=unit, authority_ref=digest(self.mandate))
        self.bindings.append(dict(role=role, member=mid, unit=unit, settled=False, status="absent"))
        return mid

    def test_tenure_and_actual_bot_identity(self):
        self.assertEqual(len(public_ids(self.db)), 26)
        seats = project_members(self.host, directory=True)["seats"]
        self.assertTrue(all(s["holder"] == s["founder"] and s["available"] for s in seats))
        self.change("engineering", "release")
        bot = bot_id("gongbu-1")
        self.db.activate_member(bot)
        self.db.appoint(bot, "core.engineering", OFFICE, authority_ref="test", scope=["read"])
        directory = project_members(self.host, directory=True)
        self.assertTrue(directory["development"])
        seat, = [s for s in directory["seats"] if s["id"] == "core.engineering"]
        self.assertNotEqual(seat["founder"], bot)
        self.assertEqual(seat["holder"], bot)
        profile = member_activity(self.host, bot)
        self.assertEqual((profile["identity"], profile["roles"]), ("常驻 BOT", ["首席工程师"]))
        self.assertEqual((profile["current"], profile["history"], profile["steps"]), ([], [], None))
        self.assertEqual(member_activity(self.host, seat["founder"])["roles"], [])

    def test_private_successor_gets_no_profile_access(self):
        self.change("decision", "release")
        mid = self.db.create_member("后任", "private-profile")["member_id"]
        self.db.activate_member(mid)
        self.db.appoint(mid, "core.decision", OFFICE, authority_ref="test", scope=["read"])
        directory = project_members(self.host, directory=True)
        self.assertNotIn(mid, json.dumps(directory))
        self.assertNotIn("private-profile", json.dumps(directory))
        with self.assertRaises(Refusal):
            member_activity(self.host, mid)

    def test_each_actual_assignment_is_separate_and_unsettled(self):
        roles = ("decision", "architecture", "engineering")
        mids = [self.assigned(role) for role in roles]
        for role, mid in zip(roles, mids):
            profile = member_activity(self.host, mid)
            row, = profile["current"]
            self.assertEqual(row["role"], self.seats[role]["role"])
            self.assertIsNone(profile["steps"])
            self.assertEqual((row["receipts"], row["steps"], row["lastReceiptAt"]), (0, None, None))
            self.assertEqual(row["proposal"], dict(model=None, tokens=None, durationMs=None, unsettled=1))
            self.assertNotIn("private-", json.dumps(profile))
        for mid in (WORKERS[0], self.seats["review"]["holder"]):
            self.assertEqual(member_activity(self.host, mid)["current"], [])
        (self.goal / "development-stop.json").write_text('{"reason":"private-stop"}')
        task, = member_activity(self.host, mids[-1])["history"]
        self.assertIn("停止", task["state"])
        self.assertNotIn("private-", json.dumps(task))

    def test_conflicts_and_unknown_fact_cannot_be_counted(self):
        mid = self.assigned("decision")
        row, = self.bindings
        for bad in ([row, row], [dict(row, role="engineering")], [dict(row, member=WORKERS[0])],
                    [dict(row, settled=True, fact="absent")]):
            self.bindings[:] = bad
            with self.assertRaises(Refusal):
                member_activity(self.host, mid)

    def test_development_roles_do_not_claim_inventory_verification(self):
        plan = dict(source="private-id", jobs=[{}], owner_goal=self.gid, objective="private")
        for uid, expected in (("file-1", "写入候选文件"), ("index", "汇总候选文件")):
            title, duty, reason = _purpose(plan, {uid})
            self.assertEqual((title, duty), ("软件修改", expected))
            self.assertNotIn("private", reason)

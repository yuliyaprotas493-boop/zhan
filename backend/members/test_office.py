from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from stage_e.roster import prepare
from .constitution import constitution
from .continuity_archive import backup, restore
from .fixtures_c import MemberFixture
from .office import change_office, office
from .port import MemberPort
from .store import MemberError


class OwnerOffice(TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.home, _, self.db = prepare(self.base / "one", self.base / "src", self.base / "org", None)
        self.first, self.second = constitution(self.db)["seats"][:2]
        self.mid = self.first["founder"]

    def command(self, action, rid, **extra):
        return dict(action=action, version=office(self.db, self.mid)["version"], requestId=rid, **extra)

    def apply(self, body, auth=lambda: True):
        return change_office(self.db, self.mid, body, authorize=auth)

    def test_rename_and_restore(self):
        original = self.db.get_member(self.mid)
        for name in ("\n", "../goal", self.second["name"], "x"*25):
            with self.assertRaises(MemberError):
                self.apply(self.command("rename", "not-used", name=name))
        self.apply(self.command("rename", "name", name="知秋"))
        member = self.db.get_member(self.mid)
        self.assertEqual((member["status"], member["created_at"]), ("candidate", original["created_at"]))
        self.apply(self.command("appoint", "one", seatId=self.first["id"]))
        self.apply(self.command("pause", "two"))
        extended = constitution(self.db, names=True)["seats"][0]
        self.assertEqual((extended["incumbent"], extended["holder"], extended["reserved"]), (None, self.mid, "知秋"))
        self.apply(self.command("resume", "three"))
        self.apply(self.command("move", "four", seatId=self.second["id"]))
        self.assertEqual(constitution(self.db, names=True)["seats"][1]["holder"], self.mid)
        before = office(self.db, self.mid)
        copy = backup(self.home, self.base / "copy")
        result = restore(self.base / "copy", self.base / "new", copy["sha256"])
        db = MemberPort(self.base / "new", {}).registry(result["organization"])
        after = office(db, self.mid)
        self.assertEqual(after["history"], before["history"])
        self.assertIsNone(after["current"])
        self.assertEqual((after["status"], db.get_member(self.mid)["display_name"]), ("paused", "知秋"))

    def test_missing_receipt_blocks_archive(self):
        fixture = MemberFixture()
        fixture.store = self.db
        assignment = fixture.assignment(fixture.member("参与人"))
        row = fixture.receipt_fact(assignment, "evidence", runtime_id="work", model_id="model")
        with closing(self.db._connect()) as db:
            db.execute("DELETE FROM responsibility_facts WHERE fact_id=?", (row["fact_id"],))
        with self.assertRaises(MemberError):
            backup(self.home, self.base / "incomplete")

    def test_missing_term_blocks_archive(self):
        self.apply(self.command("appoint", "one", seatId=self.first["id"]))
        with closing(self.db._connect()) as db:
            db.execute("DELETE FROM assignments WHERE member_id=?", (self.mid,))
        with self.assertRaises(MemberError):
            backup(self.home, self.base / "incomplete")

    def test_mid_transaction_withdrawal_rolls_back(self):
        calls = []
        def revoke():
            if calls:
                raise PermissionError()
            calls.append(True)
            return True
        before = office(self.db, self.mid)
        with self.assertRaises(MemberError):
            self.apply(self.command('appoint', 'denied', seatId=self.first['id']), lambda: False)
        with self.assertRaises(PermissionError):
            self.apply(self.command("appoint", "first", seatId=self.first["id"]), revoke)
        self.assertEqual(office(self.db, self.mid), before)

    def test_replayed_and_conflicting_writers(self):
        command = self.command("appoint", "concurrent", seatId=self.first["id"])
        with ThreadPoolExecutor(max_workers=6) as executor:
            results = list(executor.map(self.apply, [command]*12))
        self.assertEqual(sum(not item["replay"] for item in results), 1)
        self.assertEqual(len(office(self.db, self.mid)["history"]), 1)
        with self.assertRaises(MemberError):
            self.apply(dict(command, seatId=self.second["id"]))

"""Use fresh, disposable registries. No model, project command or review operations."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from stage_e.roster import prepare
from .constitution import FUNCTIONS, OFFICE, constitution
from .continuity_archive import backup, restore
from .office import ACTOR, change_office, office
from .port import MemberPort
from .store import MemberError, MemberStore
from .studio import establish, team


class Studio(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.home, _, self.store = prepare(self.root / "work", self.root / "input", self.root / "org", None)
        self.ids = {s["id"]: s["founder"] for s in constitution(self.store)["seats"]}

    def snapshot(self, store=None):
        with closing((store or self.store)._connect()) as db:
            return list(db.iterdump())

    def install(self):
        self.assertIsNone(establish(self.store, authorize=lambda: True))

    def change(self, seat, action, **fields):
        mid = self.ids["core." + seat]
        view = office(self.store, mid)
        command = dict(action=action, version=view["version"], requestId=action + "-" + seat, **fields)
        return change_office(self.store, mid, command, authorize=lambda: True)

    def vacant(self, key, store=None):
        item = team(store or self.store)[key]
        self.assertEqual((item["available"], item["holder"], item["name"]), (False, None, None))

    def test_initialization_is_only_read_tenure(self):
        before = self.snapshot()
        for key, _, _ in FUNCTIONS:
            self.vacant(key)
        self.assertEqual(self.snapshot(), before)
        self.install()
        roster = team(self.store)
        self.assertEqual(set(roster), {k for k, _, _ in FUNCTIONS})
        with closing(self.store._connect()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM assignments").fetchone()[0], 7)
            self.assertEqual(db.execute("SELECT count(*) FROM leases").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM responsibility_facts").fetchone()[0], 0)
            for key, role, duty in FUNCTIONS:
                sid, mid = "core." + key, self.ids["core." + key]
                self.assertEqual(roster[key], dict(seat=sid, role=role, duty=duty, holder=mid,
                                                    name=role, available=True))
                a = db.execute("SELECT * FROM assignments WHERE member_id=?", (mid,)).fetchone()
                self.assertEqual((a["seat_id"], a["project_id"], a["scope_json"], a["goal_ref"],
                                  a["unit_ref"], a["status"]), (sid, OFFICE, '["read"]', None, None, "active"))
                events = db.execute("SELECT event_type FROM member_events WHERE member_id=? AND actor_ref=? "
                                    "ORDER BY rowid", (mid, ACTOR))
                self.assertEqual([r[0] for r in events], ["active", "office_change"])
                self.assertEqual(office(self.store, mid)["history"][0]["action"], "appoint")
                self.assertEqual(self.store.get_member(mid)["profile"]["capabilities"], [])
        after = self.snapshot()
        establish(MemberStore(self.store.path), authorize=lambda: True)
        self.assertEqual(after, self.snapshot())

    def test_concurrent_grant_does_not_duplicate_terms(self):
        with ThreadPoolExecutor(max_workers=6) as workers:
            list(workers.map(lambda _: self.install(), range(12)))
        with closing(self.store._connect()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM assignments").fetchone()[0], 7)
            self.assertEqual(db.execute("SELECT count(*) FROM member_events WHERE event_type='office_change'")
                             .fetchone()[0], 7)

    def test_grant_rechecked_and_rollback(self):
        before = self.snapshot()
        for authorize in (None, lambda: False, lambda: 1, Mock(side_effect=[True, False])):
            self.assertRaises(MemberError, establish, self.store, authorize=authorize)
            self.assertEqual(before, self.snapshot())
        self.assertRaises(PermissionError, establish, self.store, authorize=Mock(side_effect=[True, PermissionError]))
        self.assertEqual(before, self.snapshot())
        self.install()
        self.assertRaises(MemberError, establish, self.store, authorize=lambda: False)

    def test_late_failure_cannot_publish_a_partial_team(self):
        create = self.store._new_assignment
        before = self.snapshot()

        def fail_last(*args):
            if args[7] == "core.review":
                self.assertFalse(any(s["available"] for s in team(self.store).values()))
                raise MemberError("last office unavailable")
            return create(*args)

        with patch.object(self.store, "_new_assignment", side_effect=fail_last) as attempt:
            self.assertRaises(MemberError, self.install)
            self.assertEqual(attempt.call_count, 7)
        self.assertEqual(before, self.snapshot())
        self.install()

    def test_missing_last_event_also_rolls_back(self):
        before = self.snapshot()
        emit = self.store._event

        def drop_appointment(db, mid, kind, *details):
            if mid != self.ids["core.review"] or kind != "office_change":
                emit(db, mid, kind, *details)

        with patch.object(self.store, "_event", side_effect=drop_appointment):
            self.assertRaises(MemberError, self.install)
        self.assertEqual(before, self.snapshot())

    def test_human_changes_survive_and_use_current_holder(self):
        self.install()
        self.change("decision", "pause")
        self.change("architecture", "release")
        self.change("knowledge", "rename", name="闻秋")
        self.change("knowledge", "move", seatId="core.architecture")
        self.store.retire_member(self.ids["core.engineering"])
        self.store.sleep_member(self.ids["core.resources"])
        previous = self.snapshot()
        self.install()
        self.assertEqual(previous, self.snapshot())
        for key in ("knowledge", "decision", "engineering", "resources"):
            self.vacant(key)
        moved = team(self.store)["architecture"]
        self.assertEqual((moved["role"], moved["holder"], moved["name"]),
                         ("总架构师", self.ids["core.knowledge"], "闻秋"))
        self.change("decision", "resume")
        self.assertTrue(team(self.store)["decision"]["available"])

    def test_first_use_consent_does_not_apply_to_a_new_term_of_the_same_member(self):
        self.install()
        founders = team(self.store,include_terms=True,founding_only=True)
        self.change("engineering","release")
        self.change("engineering","appoint",seatId="core.engineering")
        current = team(self.store,include_terms=True)
        self.assertEqual(current["engineering"]["holder"],founders["engineering"]["holder"])
        self.assertNotEqual(current["engineering"]["term"],founders["engineering"]["term"])
        with self.assertRaises(MemberError):
            team(self.store,include_terms=True,founding_only=True)

    def test_nonfounder_succeeds_then_changes_seat(self):
        self.install()
        self.change("decision", "release")
        self.change("knowledge", "release")
        mid = self.store.create_member("后任甲", "测试")["member_id"]
        self.store.activate_member(mid)
        a = self.store.appoint(mid, "core.decision", OFFICE, authority_ref="test", scope=["read"])
        self.install()
        self.assertEqual(team(self.store)["decision"]["holder"], mid)
        self.store.change_seat(a["assignment_id"], "core.knowledge", authority_ref="second")
        self.vacant("decision")
        successor = team(self.store)["knowledge"]
        self.assertEqual((successor["available"], successor["holder"], successor["name"]), (True, mid, "后任甲"))
        self.store.pause_member(mid)
        self.vacant("knowledge")

    def test_missing_appointment_record_does_not_authorize_a_holder(self):
        self.install()
        with closing(self.store._connect()) as db:
            db.execute("DELETE FROM member_events WHERE event_type='office_change' AND member_id=?",
                       (self.ids["core.review"],))
        self.install()
        self.vacant("review")
        self.assertTrue(team(self.store)["decision"]["available"])

    def test_first_human_change_blocks_bootstrap(self):
        self.change("architecture", "rename", name="试用甲")
        before = self.snapshot()
        self.assertRaises(MemberError, self.install)
        self.assertEqual(before, self.snapshot())

    def test_preexisting_inactive_founder_blocks_bootstrap(self):
        self.store.pause_member(self.ids["core.knowledge"])
        before = self.snapshot()
        self.assertRaises(MemberError, self.install)
        self.assertEqual(before, self.snapshot())

    def test_ended_nonfounder_term_blocks_bootstrap(self):
        mid = self.store.create_member("他人", "演练")["member_id"]
        self.store.activate_member(mid)
        a = self.store.appoint(mid, "core.knowledge", OFFICE, authority_ref="test", scope=["read"])
        self.store.end_assignment(a["assignment_id"], reason_ref="ended")
        before = self.snapshot()
        self.assertRaises(MemberError, self.install)
        self.assertEqual(before, self.snapshot())

    def test_inactive_seat_or_changed_scope_is_not_an_office(self):
        self.install()
        with closing(self.store._connect()) as db:
            db.execute("UPDATE seats SET status='paused' WHERE seat_id='core.decision'")
            db.execute("""UPDATE assignments SET scope_json='["execute"]' WHERE seat_id='core.architecture'""")
            db.execute("UPDATE assignments SET status='paused' WHERE seat_id='core.review'")
        self.install()
        for key in ("decision", "architecture", "review"):
            self.vacant(key)

    def test_migration_never_creates_or_revives_offices(self):
        for prior in (False, True):
            if prior:
                self.install()
            archive, target = self.root / f"copy-{prior}", self.root / f"restored-{prior}"
            checksum = backup(self.home, archive)["sha256"]
            new = restore(archive, target, checksum)
            store = MemberPort(target, {}).registry(new["organization"])
            before = self.snapshot(store)
            self.assertRaises(MemberError, establish, store, authorize=lambda: True)
            self.assertEqual(self.snapshot(store), before)
            for key, _, _ in FUNCTIONS:
                self.vacant(key, store)
                history = office(store, self.ids["core." + key])["history"]
                self.assertEqual(len(history), int(prior))

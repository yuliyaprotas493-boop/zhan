"""Read-only projection checks in a disposable test registry, including interrupted reads.

Use the repo's test setup for a tiny authorized development project. Its prior delivery,
verification of the source/goal and external decision are stubs, not product evidence.
No signing, submission to a service, generation, owner acceptance, or approval here.
"""
from contextlib import closing, contextmanager
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
tempfile.tempdir = str(HERE)
sys.path.insert(0, str(Path("backend").resolve()))
from members.office import change_office, office
from members.studio import team
from stage_e import reuse_grant, routes, test_review_activity as fixture


@contextmanager
def sample():
    f = fixture.ReviewActivity()
    with patch("stage_e.proposal_call.generate", side_effect=AssertionError("unexpected inference")):
        try:
            f.setUp()
            yield f
        finally:
            f.doCleanups()


def edit(f, mid, action, **data):
    body = dict(action=action, requestId="check-" + action, version=office(f.db, mid)["version"], **data)
    change_office(f.db, mid, body, authorize=f.manager.check)


class Checks(unittest.TestCase):
    def test_only_closed_duty(self):
        with sample() as f:
            self.assertNotIn("experienceReviews", f.profile())
            f.close_review()
            with closing(f.db._connect()) as monitor:
                start = monitor.execute("PRAGMA data_version").fetchone()[0]
                row = f.profile()
                self.assertEqual(row, f.profile())
                self.assertEqual(monitor.execute("PRAGMA data_version").fetchone()[0], start)
            self.assertEqual(row.get("experienceReviews"), [dict(goalId=f.gid, count=1)])
            self.assertEqual([row[k] for k in ("current", "history", "steps")], [[], [], None])
            self.assertEqual(row["experiences"], dict(confirmed=0, candidate=0))
            self.assertNotIn("experienceReviews", f.profile(f.author))
            assignment = f.db.get_assignment(f.aid)
            self.assertEqual((assignment["seat_id"], assignment["scope"], assignment["status"]),
                             (None, ["review"], "ended"))
            self.assertNotEqual(team(f.db, include_terms=True)["review"]["term"], f.aid)
            edit(f, f.reviewer, "pause")
            self.assertNotIn("experienceReviews", f.profile())
            edit(f, f.reviewer, "resume")
            self.assertEqual(f.profile().get("experienceReviews"), row["experienceReviews"])

    def test_revoked_review_duty(self):
        with sample() as f:
            f.db.review_experience(f.eid, f.reviewer, decision="confirm",
                                   review_fact_id=f.fid, reason_ref=f.authority)
            f.db.end_assignment(f.aid, reason_ref=f.authority, revoked=True)
            self.assertNotIn("experienceReviews", f.profile())

    def test_replaced_grant(self):
        with sample() as f:
            f.close_review()
            original = reuse_grant.active

            def changed(manager):
                rows = original(manager)
                self.assertEqual(len(rows), 1)
                goal, _, ref = rows[0]
                return [(goal, "other-revision", ref)]

            with patch.object(reuse_grant, "active", side_effect=changed) as hook:
                self.assertNotIn("experienceReviews", f.profile())
                hook.assert_called()

    def test_interleaved_reappointment(self):
        for role in ("review", "architecture"):
            with self.subTest(role=role), sample() as f:
                f.close_review()
                self.assertEqual(f.profile()["experienceReviews"], [dict(goalId=f.gid, count=1)])
                original = reuse_grant.active
                old = team(f.db, include_terms=True)[role]
                mid = old["holder"]
                mandate = f.manager.mandate(f.gid)

                def changed(manager):
                    edit(f, mid, "release")
                    edit(f, mid, "appoint", seatId=old["seat"])
                    new = team(f.db, include_terms=True)[role]
                    self.assertEqual(new["holder"], mid)
                    self.assertNotEqual(new["term"], old["term"])
                    self.assertFalse(manager.current(mandate))
                    return original(manager)

                with patch.object(reuse_grant, "active", side_effect=changed) as hook:
                    status, body, _ = routes.get(f.manager.wb, routes.PREFIX + "/members/" + f.reviewer)
                    hook.assert_called_once()
                printed = bool(body.get("experienceReviews"))
                next_read = bool(f.profile().get("experienceReviews"))
                print("Reappointed", role, "GET", status, "shows old review", printed,
                      "next GET shows old review", next_read, flush=True)
                self.assertIn(status, (200, 403))
                self.assertFalse(printed or next_read)


if __name__ == "__main__":
    unittest.main(verbosity=2)

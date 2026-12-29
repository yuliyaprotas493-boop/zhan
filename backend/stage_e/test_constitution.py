"""Independent local checks for the seven seats, their founders and project visibility."""
import json
from unittest import TestCase

from members.common import NotEligible
from . import routes, test_fixed_roster


class Constitution(TestCase):
    path = routes.PREFIX + "/constitution"
    names = ["个人决策大脑", "总架构师", "执行总管", "首席工程师", "资源总管", "知识总管", "独立审查官"]

    def setUp(self):
        self.fixture = test_fixed_roster.FixedRoster()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()

    def read(self, host):
        code, body, _ = routes.get(host.workbench, self.path)
        self.assertEqual(code, 200, body)
        self.assertEqual(set(body), {"seats", "principles"})
        seats, principles = body["seats"], body["principles"]
        self.assertEqual([s["name"] for s in seats], self.names)
        self.assertEqual(len({s["id"] for s in seats}), 7)
        self.assertEqual(len({s["founder"] for s in seats}), 7)
        self.assertTrue({s["id"] for s in seats}.isdisjoint(s["founder"] for s in seats))
        self.assertEqual(len(principles), 8)
        self.assertTrue(all(isinstance(p, str) and p.strip() for p in principles))
        self.assertEqual(len(set(principles)), 8)
        db = self.fixture.registry(host)
        for seat in seats:
            self.assertEqual(set(seat), {"id", "name", "purpose", "founder", "status", "incumbent"})
            self.assertTrue(seat["purpose"].strip())
            self.assertEqual(seat["status"], "candidate")
            self.assertIsNone(seat["incumbent"])
            member = db.get_member(seat["founder"])
            self.assertEqual((member["kind"], member["status"]), ("formal", "candidate"))
        payload = json.dumps(body, ensure_ascii=False)
        for private in (str(self.fixture.base), host.scope["project_id"], "private-source", "private-material"):
            self.assertNotIn(private, payload)
        return body

    def test_founders_are_distinct_and_cannot_execute(self):
        f = self.fixture
        host = f.open("local", 1)
        roster = f.roster(host, {})
        existing = {row["id"] for row in roster["bots"] + roster["operators"]}
        first = self.read(host)
        db = f.registry(host)
        for seat in first["seats"]:
            self.assertNotIn(seat["founder"], existing)
            with self.assertRaises(NotEligible):
                db.assign_task(seat["founder"], host.scope["project_id"], "not-started",
                               unit_ref="file-1", authority_ref="test-only")
        self.assertFalse(host.workbench.list_goals())
        self.assertEqual(f.roster(host, {}), roster)
        counts = f.submit(host, 1)
        self.assertEqual(f.roster(host, counts)["bots"], roster["bots"])
        self.assertEqual(self.read(host), first)

    def test_shared_identity_restart_and_project_revocation(self):
        f = self.fixture
        org = f.base / "organization"
        a = f.open("alpha", 1, organization=org)
        first = self.read(a)
        b = f.open("beta", 4, organization=org)
        self.assertNotEqual(a.scope["project_id"], b.scope["project_id"])
        self.assertEqual(a.scope["org_id"], b.scope["org_id"])
        self.assertTrue(f.registry(a).path.samefile(f.registry(b).path))
        self.assertEqual(self.read(b), first)
        a.close()
        b.close()
        reopened = f.open("alpha", 4, organization=org)
        self.assertEqual(self.read(reopened), first)
        (f.base / "alpha-work" / "REVOKED").touch()
        code, error, _ = routes.get(reopened.workbench, self.path)
        self.assertEqual(code, 403)
        self.assertEqual(set(error), {"error"})
        self.assertEqual(self.read(f.open("beta", 1, organization=org)), first)

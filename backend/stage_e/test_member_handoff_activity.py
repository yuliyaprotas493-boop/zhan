"""Disposable V9 orders only. Use local Rust receipts and throwaway test identities."""
from contextlib import closing
import json
from unittest import TestCase
from unittest.mock import patch

from members.office import change_office, office
from verification import project_review
from . import experience_verdict, reuse_grant, routes, test_engineering_acceptance


class HandoffActivity(TestCase):
    def setUp(self):
        f = self.f = test_engineering_acceptance.EngineeringAcceptance()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.db = f.host.changes.registry

    def read(self, role, *, denied=False):
        f = self.f
        mid = self.team[role]["holder"]
        with patch("stage_e.local_project._publish", side_effect=AssertionError("GET published a record")), \
                patch.object(experience_verdict, "apply", side_effect=AssertionError("GET confirmed experience")):
            code, profile, _ = routes.get(f.host.workbench, routes.PREFIX + "/members/" + mid)
        if denied:
            self.assertNotEqual(code, 200)
            self.assertNotIn("handoffs", profile)
            return
        self.assertEqual(code, 200)
        self.assertEqual((profile["current"], profile["history"], profile["steps"]), ([], [], None))
        public = json.dumps(profile, ensure_ascii=False)
        for private in (f.author.person["member"], f.reviewer.person["member"], f.reviewer.person["public_key"],
                        self.team[role]["term"], f.trial, str(f.home), "one.txt", "two.txt", "checks.txt",
                        "自动化夹具", "文件的内容换为", "一起改", "签名回执", "stage-e://"):
            self.assertNotIn(private, public)
        return profile

    def expect(self, role, status=None):
        row = self.read(role)
        if status:
            self.assertEqual(row["handoffs"], [dict(goalId=self.f.gid, role=role, status=status)])
        else:
            self.assertNotIn("handoffs", row)
        self.assertEqual(row["experiences"], dict(candidate=int(status == "candidate"),
                                                  confirmed=int(status == "confirmed")))
        return row

    def deliver(self, files=1):
        f = self.f
        f.deliver(files)
        f.verify()
        self.team = f.host.changes.mandate(f.gid)["team"]

    def test_only_signed_custody_after_acceptance_and_reopen(self):
        f = self.f
        self.deliver()
        self.expect("engineering")
        self.expect("knowledge")
        f.post("accept", f.body)
        ledger = f.host.ports["B"].target.ledger.entries()
        before = f.facts(), f.rows()
        profiles = [self.expect(role, "candidate") for role in ("engineering", "knowledge")]
        self.assertNotIn("experienceReviews", self.expect("review"))
        self.expect("decision")
        for identity in (f.author, f.reviewer):
            code, _, _ = routes.get(f.host.workbench, routes.PREFIX + "/members/" + identity.person["member"])
            self.assertNotEqual(code, 200)
        f.host.close()
        f.host = f.open_host(f.work)
        self.assertEqual(profiles, [self.expect(role, "candidate") for role in ("engineering", "knowledge")])
        self.assertEqual((f.facts(), f.rows()), before)
        self.assertEqual(f.host.ports["B"].target.ledger.entries(), ledger)

    def test_missing_evidence_is_never_repaired_by_a_read(self):
        f = self.f
        self.deliver()
        f.post("accept", f.body)
        self.expect("engineering", "candidate")
        meta = f.host.workbench.meta(f.gid)
        foreign = dict(meta, delegation=dict(meta["delegation"], coreScope={"project_id": "elsewhere"}))
        with patch.object(f.host.workbench, "meta", return_value=foreign), \
                patch("stage_e.development_learning._candidates", side_effect=AssertionError("foreign goal")):
            self.expect("engineering")
        record = f.folder / "acceptance.json"
        original = record.read_bytes()
        data = json.loads(original)
        links = data["authorExperience"]
        for fields in (dict(pending=True), dict(authorExperience=dict(zip(links, reversed(list(links.values())))))):
            record.write_text(json.dumps(dict(data, **fields)))
            self.expect("engineering")
            self.expect("knowledge")
        record.write_bytes(original)
        rec = f.host.workbench.meta(f.gid)["delegation"]["history"][0]
        for path in (f.host.root / "trial-requests" / (f.trial + ".evidence"),
                     next((f.host.root / "review-requests").glob("*.sig")),
                     f.work / "records" / rec["verification"]["history_ref"],
                     f.work / "records" / rec["bundle"]["manifest_ref"],
                     f.data / "samples/two.txt"):
            with self.subTest(item=path.name):
                backup = path.with_suffix(".test-backup")
                path.rename(backup)
                try:
                    self.expect("engineering")
                    self.expect("knowledge")
                    self.assertFalse(path.exists())
                finally:
                    backup.rename(path)
        self.expect("knowledge", "candidate")
        fact, = [r for r in f.facts() if r["unit_ref"] == "handoff.knowledge"]
        with closing(self.db._connect()) as conn:
            conn.execute("UPDATE responsibility_facts SET evidence_json='[]' WHERE fact_id=?", (fact["fact_id"],))
        self.expect("knowledge")

    def test_confirmation_requires_current_grant_and_closed_verdict(self):
        f = self.f
        self.deliver(2)
        accepted = f.post("accept", f.body)
        revision = accepted["projectDelivery"]["learning"]["revision"]
        f.post("learning", dict(f.body, action="allow", revision=revision))
        m = f.host.changes
        (gid, revision, rid), = reuse_grant.active(m)
        project_review.confirm_links(f.data, gid, f.reviewer, rid, sign=True)
        self.expect("engineering", "candidate")
        self.assertNotIn("experienceReviews", self.expect("review"))
        reuse_grant.refresh(m, {}, lambda _: None)
        self.expect("engineering", "confirmed")
        self.assertEqual(self.expect("review")["experienceReviews"], [dict(goalId=gid, count=1)])
        before = f.facts(), f.rows()
        with patch.object(reuse_grant, "active", return_value=[]):
            self.expect("engineering")
        f.post("learning", dict(f.body, action="stop", revision=revision))
        with patch("stage_e.development_learning._candidates", side_effect=AssertionError("stopped grant")):
            self.expect("engineering")
            self.assertNotIn("experienceReviews", self.expect("review"))
        self.expect("knowledge", "candidate")
        self.assertEqual((f.facts(), f.rows()), before)

    def test_grant_withdrawal_and_same_person_new_tenure(self):
        f = self.f
        self.deliver()
        f.post("accept", f.body)
        self.expect("knowledge", "candidate")
        marker = f.work / "DEVELOPMENT_REVOKED"
        marker.touch()
        self.read("knowledge", denied=True)
        marker.unlink()
        mid = self.team["knowledge"]["holder"]
        for action, fields in (("release", {}), ("appoint", {"seatId": "core.knowledge"})):
            body = dict(action=action, requestId=action, version=office(self.db, mid)["version"], **fields)
            change_office(self.db, mid, body, authorize=f.host.changes.check)
            self.expect("knowledge")
            self.expect("engineering")

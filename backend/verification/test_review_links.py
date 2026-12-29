"""Disposable signed orders only. Never use a real identity, project or model."""
from contextlib import closing
import sqlite3
from unittest import TestCase

from stage_e import test_engineering_acceptance as fixtures
from stage_e.work_site import Site, command
from .review_links import check
from .review_sources import checksum, digest, encode, parse


class ReviewLinks(TestCase):
    def order(self, count=2):
        f = self.fixture = fixtures.EngineeringAcceptance()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.deliver(count)
        f.verify()
        f.post("accept", f.body)
        site = self.site = Site(f.data, f.gid, accepted=True)
        self.store = f.host.changes.registry
        row, = [r for r in f.rows() if "handoff.engineering" in r["applies_to"]]
        eid = row["experience_id"]
        self.names = sorted(site.sources)[:count]
        req = dict(protocol="zhan.engineering-reuse.v1", action="confirm", goal=f.gid,
                   project=site.ref, scope=f.host.scope, rehearsal=False, experience=eid,
                   target=self.store.experience_review_target(eid), reviewer=f.reviewer.person,
                   seat=site.mandate["team"]["review"], author=row["member_id"], mandate=digest(site.mandate),
                   signing_means="I confirmed only the files changed together in this accepted version. "
                                 "No permission to execute, edit or accept.",
                   unit="handoff.engineering", trial=f.trial, capsule=f.body["capsuleSha256"],
                   receipt=row["evidence"][0]["sha256"], method=row["method"], conditions=row["conditions"],
                   files=sorted(digest([site.ref, k, site.sources[k]]) for k in self.names))
        self.folder = site.private / "reuse-requests"
        self.folder.mkdir(exist_ok=True, mode=0o700)
        self.ledger = site.work / "goals/.requests.sqlite3"
        self.publish(req)

    def publish(self, req):
        self.revision = digest(["unasked", req])
        self.request = dict(req, grant=digest([self.revision, "fixture"]))
        self.rid = digest(self.request)
        (self.folder / (self.rid + ".json")).write_bytes(encode(self.request))

    def choice(self, action):
        rev = digest([self.revision, self.rid, action])
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute("INSERT INTO development_reuse VALUES (?,?,?,?,?,?)",
                       (rev, self.revision, self.site.goal, self.rid, self.request["grant"], int(action == "allow")))
        self.revision = rev

    def replay(self, confirmed=False):
        with command(self.fixture.data, self.site.goal):
            return check(self.site, self.request, confirmed=confirmed)

    def blocked(self, confirmed=False):
        with self.assertRaises(ValueError):
            self.replay(confirmed)

    def test_grant_independent_signature_and_closed_review_all_required(self):
        self.order()
        self.blocked()
        self.choice("allow")
        self.assertEqual(self.replay(), self.names)
        self.blocked(True)
        req = self.request
        signed = self.fixture.reviewer.authorize(self.site, encode(req))
        path = self.folder / (self.rid + ".sig")
        path.write_bytes(signed)
        self.blocked()
        self.blocked(True)
        eid = req["experience"]
        source = "independent-review://engineering-reuse/" + self.rid
        evidence = [dict(kind=k, ref=source + "/" + k, sha256=v) for k, v in (
            ("request", self.rid), ("signature", checksum(signed)), ("reviewer", digest(req["reviewer"])))]
        authority = "reuse." + digest(eid) + "." + digest(evidence)
        holder, project = req["seat"]["holder"], req["scope"]["project_id"]
        aid = self.store.assign_task(holder, project, self.site.goal, unit_ref=req["unit"],
                                     authority_ref=authority, scope=["review"])["assignment_id"]
        fid = self.store.record_review(aid, project_id=project, goal_ref=self.site.goal, unit_ref=req["unit"],
                                       **req["target"], verdict="accepted", source_ref=source, evidence=evidence)["fact_id"]
        self.store.review_experience(eid, holder, decision="confirm", review_fact_id=fid, reason_ref=authority)
        self.blocked(True)
        self.store.end_assignment(aid, reason_ref=authority)
        self.assertEqual(self.replay(True), self.names)
        self.choice("stop")
        self.blocked(True)
        self.choice("allow")
        self.assertEqual(self.replay(True), self.names)
        reject = path.with_suffix(".reject")
        reject.touch()
        self.blocked(True)
        reject.unlink()
        path.write_bytes(bytes(64))
        self.blocked(True)
        path.write_bytes(signed)
        self.assertEqual(self.replay(True), self.names)
        with closing(sqlite3.connect(self.site.registry)) as db, db:
            db.execute("UPDATE experiences SET status='retracted' WHERE experience_id=?", (eid,))
        self.blocked(True)

    def test_acceptance_delivery_evidence_and_term_remain_bound(self):
        self.order()
        self.choice("allow")
        site = self.site
        self.assertEqual(self.replay(), self.names)
        acceptance = site.folder / "acceptance.json"
        record = parse(acceptance.read_bytes())
        for path, replacement in [
                (acceptance, encode(dict(record, pending=True))),
                (acceptance, encode(dict(record, binding=dict(record["binding"], capsule="a"*64)))),
                (site.source / self.names[0], b"another snapshot"),
                (site.folder / "files/work" / site.goal / "candidate" / self.names[0], b"another delivery"),
                (site.private / "trial-requests" / (self.fixture.trial + ".evidence"), b"{}"),
                (next((site.private / "review-requests").glob("*.sig")), bytes(64)),
                (next((site.private / "units").glob("*/runtime/receipts/*.json")), b"{}"),
                (site.folder / "continuity/HEAD", b"{}")]:
            with self.subTest(path=path.name):
                raw = path.read_bytes()
                path.write_bytes(replacement)
                self.blocked()
                path.write_bytes(raw)
        self.assertEqual(self.replay(), self.names)
        marker = site.work / "DEVELOPMENT_REVOKED"
        marker.touch()
        self.blocked()
        marker.unlink()
        with closing(sqlite3.connect(site.registry)) as db, db:
            db.execute("UPDATE responsibility_facts SET evidence_json='[]' WHERE unit_ref='handoff.engineering'")
        self.blocked()

    def test_cannot_grant_more_than_the_verified_files(self):
        self.order()
        req = self.request.copy()
        del req["grant"]
        self.publish(dict(req, files=req["files"] + [digest("unrelated")]))
        self.choice("allow")
        self.blocked()

    def test_single_file_never_a_joint_change(self):
        self.order(1)
        self.choice("allow")
        self.blocked()

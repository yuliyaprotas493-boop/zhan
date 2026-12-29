"""Automated tests only. All identities, approvals and owner actions live in a disposable project."""
from contextlib import closing
from email.message import Message
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

from batch2_protocol import digest
from orca import stage_e_mount
from verification import project_review
from . import engineering, work_order
from .development import Development
from .local_project import _publish, open_project
from .office import bind_discussions, bind_office
from .org_bridge import restore_lease
from .roster import OPERATORS
from .routes import PREFIX


class EngineeringAcceptance(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, GENAI_SPANS_DB=str(self.home / "test.sqlite3"),
                                          STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE=""))
        self.enterContext(mock.patch("stage_e.proposal_call.generate", side_effect=AssertionError("no model")))
        self.data = self.home / "data"
        self.work = self.data / "work"
        self.src = self.home / "originals"
        self.src.mkdir()
        for name in ("one.txt", "two.txt"):
            (self.src / name).write_bytes(b"before\n")
        for role in ("engineer", "reviewer"):
            engineering.create(self.home / role, role, "test-" + role, role + "-fixture")
        self.author = engineering.Operator(self.home / "engineer", "engineer")
        self.reviewer = engineering.Operator(self.home / "reviewer", "reviewer")
        engineering.settings(self.data, self.src, self.author.home / "public.json",
                             self.reviewer.home / "public.json", 2)
        self.host = self.open_host(self.work)

    def open_host(self, work):
        new = not (work / "order.json").exists()
        config = work_order.configuration(self.author.person, self.reviewer.person, 2)
        host = open_project(work, self.data / "samples", work_order.OBJECTIVE,
                            organization=self.data / "organization", development=config)
        self.addCleanup(host.close)
        host.trusted_reviewer, host.rehearsal, host.approved_objective = self.reviewer.person, False, None
        auth = dict(reviewer=self.reviewer.person, manageSeats=host.scope, deliberations=host.scope,
                    rehearsal=False, development=dict(scope=host.scope, policy=config))
        _publish(work / "authority.json", auth)
        bind_office(host, auth)
        bind_discussions(host, auth, create=new)
        Development(host, auth, None, create=new)
        host.changes.queue.publish = lambda event: None
        return host

    def post(self, op, body, *, auth="Bearer test-owner", origin="http://localhost", status=200, host=None):
        """Call the mounted V9 owner gate without opening any sockets."""
        path = "/goals" if op == "goals" else f"/workspaces/{self.gid}/{op}"
        raw = json.dumps(body).encode()
        headers = Message()
        headers["Host"], headers["Origin"] = "localhost", origin
        headers["Content-Type"], headers["Content-Length"] = "application/json", str(len(raw))
        if auth:
            headers["Authorization"] = auth
        server = SimpleNamespace(stage_e=(host or self.host).workbench, auth=b"Bearer test-owner")
        handler = SimpleNamespace(path=PREFIX + path, server=server, headers=headers,
                                  rfile=BytesIO(raw), reply=mock.Mock())
        self.assertTrue(stage_e_mount.handle_post(handler))
        code, payload, mime = handler.reply.call_args.args
        if mime == "application/zip":
            self.assertEqual(code, status)
            return payload
        value = json.loads(payload)
        self.assertEqual(code, status, value.get("error"))
        return value

    def issue(self, text, request):
        view = self.post("goals", dict(text=text, requestId=request))
        self.gid = view["id"]
        self.folder = self.host.workbench.gdir(self.gid)
        self.revision = self.home / request
        # Drive the existing worker synchronously, as in test_work_order.
        self.host.changes.queue._step(self.gid)
        return engineering.checkout(self.data, self.gid, self.author, self.revision)

    def deliver(self, count=1, *, reject=False):
        order = self.issue(f"把 {count} 个测试文件的内容换为 after。", "first")
        names = sorted(order["sources"])[:count]
        target = b"wrong\n" if reject else b"after\n"
        for name in names:
            (self.revision / name).write_bytes(target)
        notes = dict(understanding="自动化夹具", rationale="测试签收", acceptance=["文件内容为 after"])
        engineering.submit(self.data, self.gid, self.author, digest(order), self.revision, notes)
        self.host.changes.queue._step(self.gid)
        tested, log = self.home / "tested", self.home / "checks.txt"
        audit = self.data, self.gid, self.reviewer
        ref, trial = project_review.inspect(*audit, self.src, tested)
        self.assertEqual(trial["submission"]["engineer"], self.author.person)
        self.assertEqual(trial["author"], self.host.changes.mandate(self.gid)["team"]["engineering"]["holder"])
        actual = {name: (tested / name).read_bytes() for name in names}
        self.assertEqual(actual, {name: target for name in names})
        log.write_text(repr(actual))
        passed = all(raw == b"after\n" for raw in actual.values())
        project_review.decide(*audit, ref, tested, "pass" if passed else "revise",
                              "自动化夹具符合预期" if passed else "内容不符", ["逐份比对字节"], [log])
        self.host.changes.queue._step(self.gid)
        if reject:
            return
        view = self.post("advance", {})
        for expected in ([1] if count == 1 else [count, 1, count]):
            self.assertEqual(view["status"], "awaiting_review")
            final, signed = project_review.settle(*audit, ref, tested)
            self.assertEqual(signed, expected)
            view = self.post("advance", {})
        self.assertTrue(final)
        self.assertEqual(view["status"], "completed")
        self.assertFalse(view["projectDelivery"]["accepted"])
        self.body = {"capsuleSha256": view["capsuleIntegrity"]}
        self.trial = ref
        self.submission = digest(trial["submission"])

    def rows(self, host=None, *, candidates=True):
        host = host or self.host
        registry = host.changes.registry
        holders = {s["holder"] for s in self.host.changes.mandate(self.gid)["team"].values()}
        people = holders | set(OPERATORS) | {self.author.person["member"], self.reviewer.person["member"]}
        return [row for mid in sorted(people) for row in registry.list_experiences(
            mid, host.scope["project_id"], include_candidates=candidates)]

    def check_rust_candidates(self, count):
        rows = [row for row in self.rows() if row["model_scope"] == "rust"]
        self.assertEqual(len(rows), count)
        facts = self.host.changes.registry.task_facts(self.host.scope["project_id"], self.gid)
        receipts = {fact["source_ref"]: fact for fact in facts if fact["event_type"] == "receipt"}
        self.assertEqual(len(receipts), count)
        history = self.host.workbench.meta(self.gid)["delegation"]["history"]
        keys = {rec["invocation_id"]: self.host.key(restore_lease(rec).appointment.ticket) for rec in history}
        for row in rows:
            self.assertIn(row["member_id"], OPERATORS)
            self.assertEqual(row["status"], "candidate")
            evidence, = row["evidence"]
            fact = receipts.pop(evidence["ref"])
            self.assertEqual(row["member_id"], fact["member_id"])
            self.assertEqual(row["evidence"], fact["evidence"])
            raw = self.host.raw(keys[fact["runtime_id"]])
            self.assertEqual(sha256(raw).hexdigest(), evidence["sha256"])
        self.assertEqual(self.rows(candidates=False), [])

    def facts(self):
        return self.host.changes.registry.task_facts(self.host.scope["project_id"], self.gid)

    def no_acceptance(self):
        self.assertFalse((self.folder / "acceptance.json").exists())
        self.assertEqual(self.rows(), [])
        self.assertFalse(any(f["event_type"] == "handoff" for f in self.facts()))

    def verify(self):
        self.assertEqual(self.post("verify", {})["verdict"], "PASS")
        self.no_acceptance()

    def test_single_file_owner_gate_version_and_accounting_recheck(self):
        self.deliver()
        self.post("accept", self.body, status=409)
        self.verify()
        for auth in (None, "Bearer test-engineer", "Bearer test-reviewer"):
            self.post("accept", self.body, auth=auth, status=403)
        self.post("accept", self.body, origin="http://elsewhere", status=403)
        self.post("accept", dict(self.body, owner=True), status=400)
        self.post("accept", dict(capsuleSha256="0" * 64), status=409)
        self.no_acceptance()
        # Fault injection in this test's private ledger only, after a successful check.
        with closing(sqlite3.connect(self.host.root / "budget-ledger.sqlite3")) as db:
            with db:
                self.assertEqual(db.execute("UPDATE leases SET pending=1 WHERE goal_id=?", (self.gid,)).rowcount, 1)
            self.post("accept", self.body, status=409)
            self.no_acceptance()
            with db:
                db.execute("UPDATE leases SET pending=0 WHERE goal_id=?", (self.gid,))
        self.verify()
        result = self.post("accept", self.body)
        self.assertTrue(result["projectDelivery"]["accepted"])
        self.assertFalse(result["projectDelivery"]["pending"])
        self.check_rust_candidates(1)
        self.assertEqual(result["development"]["engineerId"], self.author.person["member"])
        self.assertEqual(result["development"]["reviewerId"], self.reviewer.person["member"])

        # Same organization, same source directory, different project and goal authority.
        other = self.open_host(self.home / "other-work")
        self.assertEqual(self.host.scope["org_id"], other.scope["org_id"])
        self.assertNotEqual(self.host.scope["project_id"], other.scope["project_id"])
        self.post("accept", self.body, host=other, status=404)
        self.assertEqual(self.rows(other), [])
        first_rows, prior = self.rows(), self.gid
        ticket = self.issue("把第二个测试文件的内容也换为 after。", "second")
        self.assertNotEqual(ticket["goal"], prior)
        self.assertIsNone(ticket["previous"])
        self.assertNotIn("comparisons", self.host.changes.mandate(self.gid))
        self.assertFalse(self.host.view(self.gid)["development"].get("recalled"))
        for row in first_rows:
            self.assertNotIn(row["experience_id"], json.dumps(ticket))
        self.assertEqual(self.rows(), first_rows)
        self.assertEqual(self.rows(other), [])

    def test_review_return_cannot_be_accepted(self):
        self.deliver(reject=True)
        second = engineering.checkout(self.data, self.gid, self.author, self.home / "second")
        self.assertEqual(second["previous"]["reason"], "内容不符")
        self.post("accept", dict(capsuleSha256="0" * 64), status=404)
        self.no_acceptance()

    def test_multiple_files_resume_after_registry_commit_then_retry(self):
        self.deliver(2)
        self.verify()
        learn = self.host.learn

        def lose_reply(*args, **kwargs):
            result = learn(*args, **kwargs)
            self.assertTrue(result.startswith("exp_"))
            raise OSError("test-only lost response")

        with mock.patch.object(self.host, "learn", side_effect=lose_reply):
            self.post("accept", self.body, status=503)
        partial = self.host.view(self.gid)["projectDelivery"]
        self.assertTrue(partial["accepted"] and partial["pending"])
        first, = self.rows()
        self.host.close()
        self.host = self.open_host(self.work)
        result = self.post("accept", self.body)["projectDelivery"]
        self.assertEqual(result["acceptedAt"], partial["acceptedAt"])
        self.assertFalse(result["pending"])
        saved = (self.folder / "acceptance.json").read_bytes()
        rows = self.rows()
        self.assertIn(first, rows)
        self.check_rust_candidates(3)
        self.assertEqual(self.post("accept", self.body)["projectDelivery"], result)
        self.assertEqual((self.folder / "acceptance.json").read_bytes(), saved)
        self.assertEqual(self.rows(), rows)
        self.assertEqual(self.rows(candidates=False), [])

    def test_accepted_handoffs_preserve_signed_contributions_and_settlements(self):
        self.deliver()
        self.verify()
        manager = self.host.changes
        team = manager.mandate(self.gid)["team"]
        original = manager.mandate(self.gid)["body"]["text"]
        proof_request = dict(self.body, trial=self.trial)
        proof = self.post("proof", proof_request)
        self.assertIsInstance(proof, bytes)
        before = self.facts()
        ledger = self.host.ports["B"].target.ledger.entries()
        self.assertEqual(len(ledger), 1)
        accepted = self.post("accept", self.body)
        self.assertTrue(accepted["projectDelivery"]["accepted"])
        self.assertFalse(accepted["projectDelivery"]["pending"])
        self.host.close()
        self.host = self.open_host(self.work)
        saved = (self.folder / "acceptance.json").read_bytes()
        from verification import review_inbox
        inbox = self.home / "review-inbox"
        inbox.mkdir(mode=0o700)
        batch = review_inbox.receive(self.data, self.reviewer, self.src, inbox, goal=None, wait=0)
        self.assertEqual(batch["orders"], [dict(goal=self.gid, round=1, status="skipped")])
        self.assertFalse(any(inbox.iterdir()))
        facts, rows = self.facts(), self.rows()
        retried = self.post("accept", self.body)
        self.assertEqual(retried["projectDelivery"], accepted["projectDelivery"])
        self.assertEqual(retried["development"]["calls"], [])
        self.assertEqual((self.folder / "acceptance.json").read_bytes(), saved)
        self.assertEqual(self.facts(), facts)
        self.assertEqual(self.rows(), rows)
        self.assertEqual(self.rows(candidates=False), [])
        self.assertEqual(self.post("proof", proof_request), proof)
        self.assertEqual(self.host.ports["B"].target.ledger.entries(), ledger)
        self.assertEqual([f for f in facts if f["event_type"] != "handoff"], before)

        kinds = {"engineering": "engineering_submission", "knowledge": "independent_review"}
        handoffs = [f for f in facts if f["event_type"] == "handoff"]
        self.assertCountEqual([f["unit_ref"] for f in handoffs], ["handoff." + role for role in kinds])
        experiences = [e for e in rows if e["model_scope"] == work_order.ENGINE]
        self.assertEqual(len(experiences), 2)
        record = json.loads(saved)
        decision = json.loads((self.folder / "decision-1.json").read_bytes())
        self.assertEqual(set(record["authorExperience"].values()),
                         {row["experience_id"] for row in experiences})
        self.assertEqual(accepted["projectDelivery"]["learned"], len(rows))
        self.assertEqual(accepted["projectDelivery"]["handoffLearned"], 2)
        self.assertNotIn("authorLearned", accepted["projectDelivery"])
        for role, kind in kinds.items():
            unit = "handoff." + role
            member = team[role]["holder"]
            fact, = (f for f in handoffs if f["unit_ref"] == unit)
            exp, = (e for e in experiences if e["member_id"] == member)
            self.assertEqual(fact["member_id"], member)
            self.assertNotIn(member, (team["review"]["holder"], self.author.person["member"],
                                      self.reviewer.person["member"]))
            self.assertEqual((fact["source_system"], fact["outcome"], fact["model_id"], fact["late"]),
                             ("stage-e", "accepted", work_order.ENGINE, False))
            self.assertEqual(exp["status"], "candidate")
            self.assertTrue({work_order.ENGINE, unit} <= set(exp["applies_to"]))
            self.assertEqual(exp["evidence"], fact["evidence"])
            assignment = self.host.changes.registry.get_assignment(fact["assignment_id"])
            self.assertEqual((assignment["status"], assignment["scope"]), ("ended", ["read"]))
            self.assertEqual((assignment["unit_ref"], assignment["member_id"]), (unit, member))
            self.assertEqual(fact["details"]["term"], team[role]["term"])
            self.assertEqual(fact["details"]["trial"], self.trial)
            self.assertEqual(fact["details"]["author"], digest(self.author.person))
            self.assertEqual(fact["details"]["reviewer"], digest(self.reviewer.person))
            hashes = {ref["kind"]: ref["sha256"] for ref in exp["evidence"]}
            self.assertEqual(hashes["owner_binding"], digest(record["binding"]))
            self.assertEqual(hashes[kind], self.submission if role == "engineering" else digest(decision))
            if role == "knowledge":
                self.assertEqual(hashes["trial_evidence"], decision["record"]["evidence"])
            private = json.dumps([fact, exp], ensure_ascii=False)
            for fragment in (original, "one.txt", "two.txt", "checks.txt", "逐份比对字节", "rawLogs"):
                self.assertNotIn(fragment, private)

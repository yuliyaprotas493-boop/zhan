"""Offline permission/transport tests. All dossiers and verdicts are fictional.

Exercise the real temporary project, mandates, locks, request log, publication and
routes. Stub the prior delivery and independent decision boundaries. No signing,
model calls, member approvals or real project data.
"""
from hashlib import sha256
import json
import sqlite3
from unittest import TestCase, mock

from batch2_protocol import Refusal, digest
from . import development_view, reuse_grant as grant, routes, test_development as admission
from .local_project import _publish
from .request_identity import command

TOKEN = b"test" * 16  # 64 opaque bytes; no signature or key


class ReuseGrantTests(TestCase):
    def setUp(self):
        self.case = admission.DevelopmentAdmission()
        self.addCleanup(self.case.doCleanups)
        with mock.patch.object(admission, "ASSETS", None):
            self.case.setUp()
        self.goal = self.case.send()[1]["id"]
        self.other = self.case.send(requestId="intent-002", text="另一份委托")[1]["id"]
        self.capsule = digest("same delivery bytes")
        self.receipts = {}
        for gid in (self.goal, self.other):
            path = self.case.manager.wb.gdir(gid)/"acceptance.json"
            _publish(path, dict(binding=dict(goal=gid, capsule=self.capsule), pending=False,
                                authorExperience={"unit": "candidate-" + gid}))
            self.receipts[path] = path.read_bytes()

        def source(manager, gid, candidates=None):
            record = json.loads((manager.wb.gdir(gid)/"acceptance.json").read_bytes())
            return record["authorExperience"]["unit"], dict(
                capsule=record["binding"]["capsule"], unit="proposal-1-2", entry=2,
                method="测试入口比较", conditions="同版", operation="edit", trial=digest(gid),
                controlHash=digest("control"), receipt=digest("receipt"))

        def show(manager, gid):
            state = dict(verified=True, accepted=True, pending=False)
            grant.describe(manager, gid, {}, state)
            return dict(id=gid, status="completed", capsuleIntegrity=self.capsule, projectDelivery=state)

        self.enterContext(mock.patch.object(grant.development_recall, "reviewable", source))
        self.enterContext(mock.patch.object(type(self.case.manager.registry), "experience_review_target",
                                            lambda _, eid: {"candidate_sha256": digest(eid)}))
        self.enterContext(mock.patch.object(development_view, "show", show))
        self.apply = self.enterContext(mock.patch.object(grant.experience_verdict, "apply",
                                                        side_effect=Refusal("fixture")))
        self.verify = self.enterContext(mock.patch.object(grant.experience_verdict, "verify",
                                                         side_effect=Refusal("fixture")))
        self.path = routes.PREFIX + "/workspaces/" + self.goal
        self.seen, self.events = {}, []
        self.folder = self.case.host.root/"reuse-requests"

    def tearDown(self):
        for path, raw in self.receipts.items():
            self.assertEqual(path.read_bytes(), raw)

    def restart(self):
        self.case.host.close()
        self.case.open()
        self.seen.clear()

    def refresh(self):
        grant.refresh(self.case.manager, self.seen, self.events.append)

    def state(self, status, response=None):
        code, view, kind = response or routes.get(self.case.manager.wb, self.path)
        self.assertEqual((code, kind), (200, "json"))
        self.assertEqual((view["id"], view["capsuleIntegrity"]), (self.goal, self.capsule))
        item = view["projectDelivery"]["learning"]
        self.assertEqual(set(item), {"status", "revision"})
        self.assertEqual(item["status"], status)
        self.assertRegex(item["revision"], r"^[0-9a-f]{64}$")
        return item["revision"]

    def body(self, action, revision):
        return dict(action=action, revision=revision, capsuleSha256=self.capsule)

    def post(self, body, gid=None):
        path = self.path if not gid else routes.PREFIX + "/workspaces/" + gid
        return routes.post(self.case.manager.wb, path + "/learning", body)

    def allow(self):
        self.state("waiting", self.post(self.body("allow", self.state("available"))))
        return next(self.folder.glob("*.json"))

    def test_stale_cross_goal_and_extra_fields_are_not_permissions(self):
        body = self.body("allow", self.state("available"))
        self.assertEqual(routes.get(self.case.manager.wb, self.path + "/learning")[0], 404)
        self.assertEqual(self.post(body, self.other)[0], 409)
        for wrong in ({}, dict(body, action="confirm"), dict(body, grant=digest("client")),
                      dict(body, revision=""), dict(body, capsuleSha256=digest("other"))):
            self.assertEqual(self.post(wrong)[0], 409)
        self.assertEqual(grant.active(self.case.manager), [])
        self.assertFalse(self.folder.exists())
        waiting = self.state("waiting", self.post(body))
        self.assertEqual(self.post(body)[0], 409)
        stop = self.body("stop", waiting)
        self.assertEqual(self.post(stop, self.other)[0], 409)
        disabled = self.state("disabled", self.post(stop))
        self.assertNotEqual(disabled, body["revision"])
        self.assertEqual(self.post(body)[0], 409)
        self.state("waiting", self.post(self.body("allow", disabled)))
        self.assertEqual(self.post(stop)[0], 409)
        self.assertEqual(len(list(self.folder.glob("*.json"))), 1)

    def test_request_binding_restart_collection_and_stopping(self):
        path = self.allow()
        req = json.loads(path.read_bytes())
        self.assertEqual(path.stem, sha256(path.read_bytes()).hexdigest())
        self.assertEqual(path.read_bytes(), json.dumps(req, ensure_ascii=False, sort_keys=True,
                                                       separators=(",", ":")).encode())
        m = self.case.manager
        order = m.mandate(self.goal)
        expected = dict(protocol="zhan.control-reuse.v1", action="confirm", goal=self.goal,
                        capsule=self.capsule, project=m.ref, scope=m.host.scope, rehearsal=False,
                        mandate=digest(order), author=order["team"]["decision"]["holder"],
                        seat=order["team"]["review"], reviewer=self.case.reviewer,
                        experience="candidate-" + self.goal, unit="proposal-1-2")
        self.assertEqual({k: req[k] for k in expected}, expected)
        self.assertRegex(req["grant"], r"^[0-9a-f]{64}$")
        self.assertNotIn(self.case.body["text"], path.read_text())
        revision = self.state("waiting")
        self.restart()
        self.assertEqual(self.state("waiting"), revision)
        self.refresh()
        path.with_suffix(".sig").write_bytes(TOKEN)
        self.state("waiting")  # Reading a decision alone must not apply it.
        self.apply.assert_not_called()
        self.verify.assert_called_once()
        with command(self.case.manager.wb, self.goal):
            self.refresh()
        self.apply.assert_not_called()

        def confirmed(manager, request, token, *, authorize):
            self.assertIs(manager, self.case.manager)
            self.assertEqual((request, token), (req, TOKEN))
            self.assertTrue(authorize())
            self.verify.side_effect = None
            return "fixture"

        self.apply.side_effect = confirmed
        self.refresh()
        self.refresh()
        self.apply.assert_called_once()
        self.assertEqual(self.events, [dict(goalId=self.goal)])
        self.assertEqual(self.state("enabled"), revision)
        allowed = self.apply.call_args.kwargs["authorize"]
        disabled = self.state("disabled", self.post(self.body("stop", revision)))
        self.assertFalse(allowed())
        self.restart()
        self.refresh()
        self.assertEqual(self.state("disabled"), disabled)
        self.assertEqual(grant.active(self.case.manager), [])
        self.apply.assert_called_once()

    def test_stop_before_late_result_or_partial_file(self):
        path = self.allow()
        revision = self.state("waiting")
        self.refresh()
        sig = path.with_suffix(".sig")
        sig.write_bytes(TOKEN[:13])
        with self.assertLogs(level="WARNING"):
            self.refresh()
        self.assertEqual(self.state("waiting"), revision)
        self.state("disabled", self.post(self.body("stop", revision)))
        sig.write_bytes(TOKEN)
        self.refresh()
        self.restart()
        self.refresh()
        self.state("disabled")
        self.assertEqual(self.events, [])
        self.apply.assert_not_called()
        self.verify.assert_not_called()

    def test_interrupted_publication_restored_from_log(self):
        body = self.body("allow", self.state("available"))
        with mock.patch.object(grant, "_publish", side_effect=OSError("private path")):
            code, error, _ = self.post(body)
        self.assertEqual(code, 503)
        self.assertNotIn("private path", str(error))
        self.assertFalse(list(self.folder.glob("*.json")))
        revision = self.state("waiting")
        self.restart()
        self.refresh()
        self.assertEqual(len(list(self.folder.glob("*.json"))), 1)
        self.assertEqual(self.state("waiting"), revision)
        self.assertEqual(self.post(body)[0], 409)
        self.apply.assert_not_called()
        self.assertEqual(self.events, [])

    def test_interrupted_member_update_is_stoppable(self):
        path = self.allow()
        revision = self.state("waiting")
        path.with_suffix(".sig").write_bytes(TOKEN)
        self.apply.side_effect = OSError("incomplete write")
        with self.assertLogs(level="WARNING"):
            self.refresh()
        self.assertEqual(self.events, [])
        self.assertEqual(self.state("waiting"), revision)
        allowed = self.apply.call_args.kwargs["authorize"]
        self.state("disabled", self.post(self.body("stop", revision)))
        self.assertFalse(allowed())
        self.restart()
        self.refresh()
        self.apply.assert_called_once()
        self.state("disabled")

    def test_rejection_requires_distinct_signed_action_and_no_conflict(self):
        path = self.allow()
        req = json.loads(path.read_bytes())
        revision = self.state("waiting")
        path.with_suffix(".reject").write_bytes(TOKEN)
        with self.assertLogs(level="WARNING"):
            self.refresh()  # Real verifier rejects the test bytes.
        self.assertEqual(self.state("waiting"), revision)
        self.assertEqual(self.events, [])
        with mock.patch.object(grant, "_verified", return_value=True) as checked:
            self.restart()
            self.refresh()
            checked.assert_called_once_with(self.case.host, json.dumps(dict(req, action="reject"),
                ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(), TOKEN)
            self.assertEqual(self.events, [dict(goalId=self.goal)])
            self.assertEqual(self.state("rejected"), revision)
            path.with_suffix(".sig").write_bytes(TOKEN)
            with self.assertLogs(level="WARNING"):
                self.refresh()
            self.assertEqual(self.state("waiting"), revision)
        self.apply.assert_not_called()
        self.verify.assert_not_called()

    def test_changed_request_never_reaches_decision_consumer(self):
        path = self.allow()
        path.with_suffix(".sig").write_bytes(TOKEN)
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertLogs(level="WARNING"):
            self.refresh()
        self.assertEqual(self.events, [])
        self.state("disabled", self.post(self.body("stop", self.state("waiting"))))
        self.verify.assert_not_called()
        self.apply.assert_not_called()

    def test_owner_grant_revoked_before_collection(self):
        path = self.allow()
        revision = self.state("waiting")
        path.with_suffix(".sig").write_bytes(TOKEN)
        (self.case.root/"DEVELOPMENT_REVOKED").touch()
        with self.assertLogs(level="WARNING"):
            self.refresh()
        code, error, _ = self.post(self.body("stop", revision))
        self.assertEqual(code, 403)
        self.assertTrue(error["grantStopped"])
        self.assertEqual(self.events, [])
        self.apply.assert_not_called()

    def test_same_process_retry_after_storage_failure(self):
        path = self.allow()
        revision = self.state("waiting")
        path.with_suffix(".sig").write_bytes(TOKEN)
        self.apply.side_effect = [grant.experience_verdict.TemporarilyUnavailable("fixture"),
                                  sqlite3.OperationalError(), OSError(), "fixture"]
        with mock.patch.object(grant, "monotonic", return_value=10) as clock:
            with self.assertLogs(level="WARNING"):
                self.refresh()
            self.assertEqual(self.state("waiting"), revision)
            self.refresh()  # first retry on the very next scan
            self.assertEqual(self.apply.call_count, 2)
            self.refresh()
            self.assertEqual(self.apply.call_count, 2)
            clock.return_value += 2
            self.refresh()
            self.assertEqual(self.apply.call_count, 3)
            clock.return_value += 3
            self.refresh()
            self.assertEqual(self.apply.call_count, 3)
            self.assertEqual(self.events, [])
            clock.return_value += 1
            self.verify.side_effect = None
            self.refresh()
            self.refresh()
        self.assertEqual(self.apply.call_count, 4)
        for attempt in self.apply.call_args_list:
            self.assertEqual(attempt.args, (self.case.manager, json.loads(path.read_bytes()), TOKEN))
            self.assertTrue(attempt.kwargs["authorize"]())
        self.assertEqual(self.events, [dict(goalId=self.goal)])
        self.assertEqual(self.state("enabled"), revision)

    def test_denied_decision_does_not_change_owner_receipt_or_enable(self):
        path = self.allow()
        revision = self.state("waiting")
        path.with_suffix(".sig").write_bytes(TOKEN)
        with self.assertLogs(level="WARNING"):
            self.refresh()  # The independent decision boundary raises Refusal.
        self.refresh()
        self.apply.assert_called_once()
        self.assertEqual(self.state("waiting"), revision)
        self.assertEqual(self.events, [])
        allowed = self.apply.call_args.kwargs["authorize"]
        disabled = self.state("disabled", self.post(self.body("stop", revision)))
        self.state("waiting", self.post(self.body("allow", disabled)))
        self.assertFalse(allowed())  # Reallow cannot revive an old authorization callback.

    def test_no_eligible_source_means_no_learning_action(self):
        body = self.body("allow", self.state("available"))
        with mock.patch.object(grant.development_recall, "reviewable", side_effect=Refusal("ineligible")):
            code, view, _ = routes.get(self.case.manager.wb, self.path)
            self.assertEqual(code, 200)
            self.assertEqual(view["projectDelivery"], dict(verified=True, accepted=True, pending=False))
            self.assertEqual(self.post(body)[0], 403)
        self.assertEqual(grant.active(self.case.manager), [])
        self.assertFalse(self.folder.exists())

    def test_mounted_json_contract_without_a_server(self):
        from email.message import Message
        from io import BytesIO
        from types import SimpleNamespace
        from orca import stage_e_mount

        data = json.dumps(self.body("allow", self.state("available"))).encode()
        headers = Message()
        headers["Host"] = "localhost"
        headers["Origin"] = "http://localhost"
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = str(len(data))
        headers["Authorization"] = "Bearer fixture"
        server = SimpleNamespace(stage_e=self.case.manager.wb, auth=b"Bearer fixture")
        handler = SimpleNamespace(path=self.path + "/learning", server=server, headers=headers,
                                  rfile=BytesIO(data), reply=mock.Mock())
        self.assertTrue(stage_e_mount.handle_post(handler))
        code, payload, mime = handler.reply.call_args.args
        self.assertEqual(mime, "application/json; charset=utf-8")
        self.state("waiting", (code, json.loads(payload), "json"))
        self.apply.assert_not_called()

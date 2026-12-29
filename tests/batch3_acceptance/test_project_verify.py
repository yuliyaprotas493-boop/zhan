"""Project verification via loopback HTTP, with real local files and no signed review."""
from hashlib import sha256
import json
from unittest import TestCase

if __package__:
    from . import test_project_http as http
else:
    import test_project_http as http


class ProjectVerification(TestCase):
    serve = http.ProjectHTTP.serve
    request = http.ProjectHTTP.request

    def setUp(self):
        http.ProjectHTTP.setUp(self)
        case = self.case
        case.open()
        self.serve(case.core.workbench)
        view = self.request("/goals", self.order)
        self.gid = view["id"]
        self.workspace = "/workspaces/" + self.gid
        self.verify = self.workspace + "/verify"
        self.assertEqual(view["status"], "awaiting_review")
        self.assertIs(view["task_passed"], False)
        self.assertIs(view["deliverable"]["present"], False)
        files = case.wb.gdir(self.gid) / "files"
        self.outputs = [files / "work" / self.gid / "hash" / f"{i}.json" for i in range(2)]
        facts = {item["path"]: item["sha256"] for item in view["artifacts"]}
        self.assertEqual(facts, {str(p.relative_to(files)): sha256(p.read_bytes()).hexdigest()
                                 for p in self.outputs})
        self.original = self.execution_evidence()
        self.assertEqual(len(self.original["receipts"]), 2)

    def execution_evidence(self):
        meta = self.case.wb.meta(self.gid)
        self.assertFalse(meta["modelCalls"])
        self.assertEqual(meta["status"], "awaiting_review")
        return dict(receipts={p: p.read_bytes() for p in self.case.raw()},
                    attempts=meta["attempts"], history=meta["delegation"]["history"],
                    capsule=meta["capsule"])

    def check_unsigned(self, report, integrity):
        self.assertIs(report["task_passed"], False)
        self.assertIs(report["integrity_passed"], integrity)
        self.assertIsInstance(report["verdict"], str)
        self.assertNotEqual(report["verdict"], "PASS")
        self.assertEqual(report["overall"], "integrity_passed_task_not_passed" if integrity else "neither_passed")
        if "taskVerdict" in report:
            self.assertIs(report["taskVerdict"]["passed"], False)
        if "integrityVerdict" in report:
            self.assertIs(report["integrityVerdict"]["passed"], integrity)
        self.assertLessEqual(set(report), {"verdict", "task_passed", "integrity_passed",
                                          "overall", "taskVerdict", "integrityVerdict", "failing", "reason"})
        payload = json.dumps(report)
        for private in (str(self.case.root), self.case.ref, "remoteRefs", "verifiedCapsule",
                        "sourceFingerprints", "invocationId", "runtimeIntervalNs", "checks"):
            self.assertNotIn(private, payload)

    def test_verification_is_not_review_and_rechecks_authority(self):
        pending = self.request(self.verify)
        self.check_unsigned(pending, False)
        self.assertEqual(pending["verdict"], "PENDING")
        for body in ({}, None, {}):
            self.check_unsigned(self.request(self.verify, body), True)
        view = self.request(self.workspace)
        self.assertIs(view["task_passed"], False)
        self.assertIs(view["deliverable"]["present"], False)
        self.case.core.authorize_plan = lambda *_: False
        for body in (None, {}):
            self.request(self.verify, body, 403)
        self.assertEqual(self.execution_evidence(), self.original)

    def test_get_and_post_detect_same_length_output_change(self):
        self.check_unsigned(self.request(self.verify, {}), True)
        first, second = self.outputs
        replacement = second.read_bytes()
        self.assertEqual(len(first.read_bytes()), len(replacement))
        self.assertNotEqual(first.read_bytes(), replacement)
        first.write_bytes(replacement)
        for body in (None, {}, None):
            self.check_unsigned(self.request(self.verify, body), False)
        view = self.request(self.workspace)
        self.assertIs(view["task_passed"], False)
        self.assertIs(view["integrity_passed"], False)
        self.assertIs(view["deliverable"]["present"], False)
        self.assertEqual(first.read_bytes(), replacement)
        self.assertEqual(self.execution_evidence(), self.original)

    def check_receipt_drift(self):
        altered = self.execution_evidence()
        self.assertNotEqual(altered["receipts"], self.original["receipts"])
        for body in (None, {}, None):
            self.check_unsigned(self.request(self.verify, body), False)
        view = self.request(self.workspace)
        self.assertIs(view["task_passed"], False)
        self.assertIs(view["integrity_passed"], False)
        self.assertEqual(self.execution_evidence(), altered)

    def test_receipt_missing_after_verification(self):
        self.check_unsigned(self.request(self.verify, {}), True)
        self.case.raw()[0].unlink()
        self.check_receipt_drift()

    def test_receipt_output_changed_for_same_invocation(self):
        self.check_unsigned(self.request(self.verify, {}), True)
        first, second = self.case.raw()
        raw = json.loads(first.read_bytes())
        other_output = json.loads(second.read_bytes())["output"]
        self.assertNotEqual(raw["output"], other_output)
        first.write_bytes(first.read_bytes().replace(raw["output"].encode(), other_output.encode(), 1))
        self.assertEqual(json.loads(first.read_bytes()), dict(raw, output=other_output))
        self.check_receipt_drift()

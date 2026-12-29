"""Real offline Rust and ProjectHost with temporary grants. No model, approval or signature."""
from copy import deepcopy
import json
import os
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import change_review, test_project_host
from .project_jobs import proposal


class ChangeReview(TestCase):
    def setUp(self):
        f = self.f = test_project_host.Project()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.enterContext(patch.dict(os.environ, GENAI_SPANS_DB=str(f.root / "ledger.db")))
        f.open()
        self.host = f.core
        self.gid = "g-0123456789"
        self.before = {"one.txt": "甲\r\n中间\r\n乙", "第二 项.txt": "abbbc\n"}
        self.after = {"one.txt": "乙\r\n中间\r\n丙", "第二 项.txt": "abbXbc\n"}
        inventory, jobs = [], []
        for path, old in self.before.items():
            ref = f.material(path, old)
            inventory.append(dict(path=path, ref=ref, sha256=test_project_host.checksum(old)))
            new = self.after[path]
            jobs.append(dict(op="replace", output="candidate/" + path, old=old, new=new,
                             sources=[ref], expected_sha256=test_project_host.checksum(new)))
        self.base = dict(**f.core.scope, objective="授权本机样例", inventory=inventory,
                         development={"files": 4}, policy_version=1, index_ref=f.index, lanes=2)
        self.source = f.store("plan", self.base)
        self.edits = [dict(path="one.txt", old="乙", new="丙"),
                      dict(path="one.txt", old="甲", new="乙"),
                      dict(path="第二 项.txt", old="abbbc\n", new="abbXbc\n")]
        self.plan = dict(**f.core.scope, objective="样例修改", source=self.source, owner_goal=self.gid,
                         policy_version=1, lanes=2, jobs=jobs, index_ref=f.index,
                         acceptance=["核对样例"], proposal=self.proposal_ref(self.edits))
        f.ref = f.store("plan", self.plan)
        f.per_unit = {f"file-{i}": job["sources"] for i, job in enumerate(jobs, 1)}
        f.per_unit["index"] = [f.index]
        self.grants = {self.source, f.ref}
        f.core.authorize_plan = lambda scope, ref: scope == f.core.scope and ref in self.grants
        self.checks = {}

        def inspect(key, bundle):
            self.checks[key["unit_id"]] = change_review.compare(self.host, key, bundle)
            return None

        self.host.review_for = inspect
        view = f.wb.submit(self.plan["objective"], proposal(f.ref, self.plan), _gid=self.gid)
        self.assertEqual(view["status"], "awaiting_review", f.wb.meta(self.gid)["log"])
        self.assertEqual(len(f.raw()), 2)
        self.assertEqual(set(self.checks), {"file-1", "file-2"})
        self.check = self.checks["file-1"]
        self.key, self.bundle = self.check["key"], self.check["bundle"]

    def proposal_ref(self, edits):
        return self.f.store("proposal", dict(result=dict(acceptance=["核对样例"], edits=edits)))

    def test_real_write_and_independent_index(self):
        self.assertEqual(change_review.compare(self.host, self.key, self.bundle), self.check)
        self.assertEqual(self.check["method"], "changes.python-literal-splice.v1")
        self.assertEqual(self.check["receipt_sha256"], test_project_host.checksum(self.host.raw(self.key)))
        units = change_review._rebuild(self.host, self.plan, self.base)
        expected = {"candidate/" + k: test_project_host.checksum(v) for k, v in self.after.items()}
        index = (json.dumps(expected, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
        job, actual, inputs = units["index"]
        self.assertEqual(actual, index)
        self.assertEqual(job["expected_sha256"], test_project_host.checksum(index))
        self.assertEqual(inputs, [self.checks[k]["inputs"][0] for k in ("file-1", "file-2")])
        self.assertEqual(self.check["output_sha256"], expected["candidate/one.txt"])
        self.assertFalse((self.f.wb.gdir(self.gid) / "files" / "work" / self.gid / "manifest.json").exists())

    def test_single_file_final_tree_has_no_unapproved_extra_output(self):
        gid = "g-1023456789"
        plan = dict(self.plan, owner_goal=gid, jobs=self.plan["jobs"][:1],
                    proposal=self.proposal_ref(self.edits[:2]))
        ref = self.f.store("plan", plan)
        self.grants.add(ref)
        result = self.f.wb.submit(plan["objective"], proposal(ref, plan), _gid=gid)
        self.assertEqual(result["status"], "awaiting_review")
        check = self.checks["file-1"]
        self.assertEqual(check["key"]["goal_id"], gid)
        files = self.f.wb.gdir(gid) / "files"
        (files / "unexpected").touch()
        with self.assertRaises(Refusal):
            change_review.compare(self.host, check["key"], check["bundle"])

    def test_tampering_and_revoked_baseline(self):
        for ref in (self.source, self.f.ref):
            self.grants.remove(ref)
            with patch.object(change_review, "read_source", side_effect=AssertionError), self.assertRaises(Refusal):
                change_review.compare(self.host, self.key, self.bundle)
            self.grants.add(ref)
        output = f"work/{self.gid}/candidate/one.txt"
        private = self.host.folder(self.key)
        for path in [self.f.project / "one.txt", private / "candidate" / output,
                     self.f.wb.gdir(self.gid) / "files" / output,
                     private / "runtime/receipts" / (self.key["invocation_id"] + ".json")]:
            original = path.read_bytes()
            path.write_bytes(b"!" * len(original))
            with self.subTest(path=path.name), self.assertRaises(Refusal):
                change_review.compare(self.host, self.key, self.bundle)
            path.write_bytes(original)
        other = self.checks["file-2"]["bundle"]
        for attr in ("contract_ref", "candidate_ref", "manifest_ref", "artifact_digest"):
            with self.subTest(field=attr), self.assertRaises(Refusal):
                change_review.compare(self.host, self.key, dict(self.bundle, **{attr: other[attr]}))

    def test_misleading_proposal_or_consistent_but_wrong_jobs(self):
        for first in (dict(self.edits[2], old="bb"), self.edits[1], dict(self.edits[1], old="甲\r\n中间")):
            edits = [first, self.edits[1], self.edits[2]]
            with self.assertRaises(Refusal):
                change_review._rebuild(self.host, dict(self.plan, proposal=self.proposal_ref(edits)), self.base)
        for change in (dict(new="多写", expected_sha256=test_project_host.checksum("多写")),
                       dict(output="candidate/else"), dict(sources=[])):
            plan = deepcopy(self.plan)
            plan["jobs"][0].update(change)
            with self.assertRaises(Refusal):
                change_review._rebuild(self.host, plan, self.base)

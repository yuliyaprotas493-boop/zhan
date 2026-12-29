"""Independent ZM-06 process checks. No browser, models or owner acceptance.

Set ZHAN_QA_PACKAGE to an installed project package that matches the checkout.
Real enrollment and role subprocesses operate only on temporary data.
"""
from base64 import b64encode
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest import mock

from batch2_protocol import digest
from verification import text_audit
from . import personal_space, test_work_order, text_programs, text_service, work_site
from .continuity.trial import ProjectSeal
from .local_project import _publish
from .project_shelf import Shelf

ASK = '  请 将 全部文件中的 「云朵」统一替换成“棉花云” 。 '
PACKAGE = os.environ.get("ZHAN_QA_PACKAGE")


@unittest.skipUnless(PACKAGE, "set ZHAN_QA_PACKAGE to run the installed role checks")
class Commission(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        kit = Path(PACKAGE).resolve(strict=True)
        cls.seal = ProjectSeal(kit, (kit/"manifest.json").read_bytes())
        # Use the real released binaries without needing a Cargo build in the checkout.
        from . import execution, planner
        for module, field, key in ((execution, "RUNTIME_BIN", "gen-runtime"),
                                   (planner, "RUNTIME_BIN", "gen-runtime"),
                                   (planner, "KERNEL_BIN", "genkernel")):
            binary, = (kit/name for name in cls.seal.binaries if Path(name).name == key)
            cls.enterClassContext(mock.patch.object(module, field, binary))
        base = Path(cls.enterClassContext(TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, STAGE_E_MODEL_ALLOW_PAID="0",
                                              CONSOLE_CORE_BIN=str(kit/"backend/core-rust/target/release/console-core"),
                                              GENAI_SPANS_DB=str(base/"test.sqlite3")))
        cls.enterClassContext(mock.patch("stage_e.proposal_call.generate", side_effect=AssertionError("model")))
        cls.profile = base/".local/share/zhan/personal"
        cls.profile.mkdir(mode=0o700, parents=True)
        personal_space.open_space(cls.profile, create=True)
        state = cls.desktop = SimpleNamespace(profile=cls.profile, owner=digest(personal_space._sealed(cls.profile)))
        cls.people = text_programs.enroll(cls.seal, state.profile, state.owner, lambda: True)

    def project(self, files):
        self.files = files
        shelf = self.shelf = Shelf(self.profile, "a"*32, lambda: True)
        shelf.programs = self.people
        form = dict(title=self._testMethodName, orders=1, **self.people, files=[
            dict(path=k, size=len(v), sha256=sha256(v).hexdigest()) for k, v in files.items()])
        self.plan = shelf.preview(form)
        f = self.f = test_work_order.Issued()
        f.data = shelf.create(form, self.plan["preview"], [b64encode(v).decode() for v in files.values()])
        f.work, f.public = f.data/"work", self.people
        f.body = dict(text=ASK, requestId="commission-one")
        self.addCleanup(f.close)
        self.open()
        _publish(f.work/".owner", "test"*10)
        shelf.mark_started(self.plan["id"])

    def open(self):
        f = self.f
        f.open()
        f.host.workbench.trial = self.seal
        hub = SimpleNamespace(publish=lambda event: None)
        current = SimpleNamespace(host=f.host, desktop=self.desktop, retiring=False, authorize=lambda: True,
                                  server=SimpleNamespace(stage_e_hub=hub))
        self.service = text_service.Service(current, SimpleNamespace(data=f.data, plan=self.plan))
        self.addCleanup(self.service.engine.close)
        f.host.workbench.text_service = self.service

    def remaining(self):
        return self.shelf.inspect(self.plan["id"])["remaining"]

    def request(self):
        code, view, _ = self.f.send()
        self.assertEqual(code, 200, view)
        self.gid = view["id"]
        self.folder = self.f.work/"goals"/self.gid
        self.assertEqual(self.remaining(), 0)
        self.f.queue._step(self.gid)
        self.inbox = self.f.work/"private"

    def test_unedited_page_break(self):
        self.project({"a.txt": "云朵".encode(), "book.rst": b"chapter I\fchapter II"})
        code, view, _ = self.f.send()
        if code == 409:
            self.assertTrue(view.get("textScope"), view)
            self.assertEqual(self.remaining(), 1)
            return
        self.request()
        self.service.tick()
        self.assertTrue(list((self.inbox/"engineering-requests").glob("*.candidate")),
                        f"remaining={self.remaining()} failures={len(self.service.failures)}")

    def restart(self):
        self.service.stop.set()
        self.service.engine.close()
        self.f.close()
        self.shelf = Shelf(self.profile, "b"*32, lambda: True)
        latest = self.shelf.inspect(self.plan["id"])
        self.assertEqual(latest["remaining"], 0)
        self.assertEqual(self.shelf.reopen(latest["id"], latest["preview"]), self.f.data)
        self.assertEqual(text_programs.binding(self.profile, self.desktop.owner, latest), self.people)
        self.open()

    def test_resume_until_receipts(self):
        from . import work_order
        self.project({"guide/术语.MD": "云朵云朵\r\n".encode(),
                      "index.JSON": '{"unit":["云朵",1.0e1,false,"\\u96e8"]}\n'.encode(),
                      "unchanged.txt": b"no change\n"})
        f = self.f
        self.assertNotEqual(self.people["reviewer"]["public_key"], self.people["engineer"]["public_key"])
        self.assertNotEqual((f.data/"samples/index.JSON").stat().st_ino,
                            (f.data.parent/"reference/samples/index.JSON").stat().st_ino)
        for text in ("不要"+ASK, ASK+"\n", ASK+"另发一份", ASK.replace("云朵", "unit")):
            code, view, _ = f.send(text=text)
            self.assertEqual((code, view.get("textScope"), self.remaining()), (409, True, 1))
        self.request()
        with self.subTest("a second request containing a newline must also be rejected"):
            code, view, _ = f.send(requestId="linebreak", text=ASK+"\n")
            self.assertEqual((code, view.get("textScope")), (409, True))
        self.assertEqual(f.send(requestId="retry")[1]["id"], self.gid)
        self.assertTrue(f.send(requestId="extra", text=ASK.replace("棉花云", "雨"))[1]["orderLimitReached"])
        gid = self.gid
        f.host.control(gid, "pause")
        self.service.tick()
        eng = self.inbox/"engineering-requests"
        self.assertFalse(list(eng.glob("*.candidate")))
        f.host.control(gid, "resume")
        self.restart()
        self.service.tick()
        candidate, = eng.glob("*.candidate")
        signed = candidate.read_bytes()
        f.queue._step(gid)
        trial, _ = work_site.Site(f.data, gid).trial(1)
        work_order.check_trial(trial)
        self.assertEqual((trial["original"], trial["submission"]["engineer"]), (ASK, self.people["engineer"]))
        inbox = self.inbox/"trial-requests"
        marker = f.work/"DEVELOPMENT_REVOKED"
        marker.touch()
        self.service.tick()
        self.assertFalse(list(inbox.glob("*.decision")))
        marker.unlink()
        self.restart()
        self.service.tick()
        decision, = inbox.glob("*.decision")
        verdict = json.loads(decision.read_bytes())
        work_order.verify(self.people["reviewer"], verdict["record"], verdict["signature"])
        evidence = decision.with_suffix(".evidence").read_bytes()
        self.assertEqual(sha256(evidence).hexdigest(), verdict["record"]["evidence"])
        report = json.loads(json.loads(evidence)["rawLogs"]["text-check.json"])
        expected = {k: v.replace("云朵".encode(), "棉花云".encode()) for k,v in self.files.items()}
        self.assertEqual(text_audit.audit(ASK, self.files, expected), report)
        self.assertEqual(report["matches"], {"guide/术语.MD": 2, "index.JSON": 1})
        self.restart()
        f.queue._step(gid)
        for total in (2, 3, 5):
            view = f.host.advance(gid)
            self.assertEqual(view["status"], "awaiting_review")
            self.service.tick()
            self.assertEqual(len(list((self.inbox/"review-requests").glob("*.sig"))), total)
        self.assertEqual(f.host.advance(gid)["status"], "completed")
        for name, raw in expected.items():
            if name in report["matches"]:
                self.assertEqual((self.folder/"files/work"/gid/"candidate"/name).read_bytes(), raw)
        self.assertEqual(work_site.materials(f.data/"samples", sealed=True), self.files)
        self.assertEqual(work_site.materials(f.data.parent/"reference/samples", sealed=True), self.files)
        self.assertEqual(candidate.read_bytes(), signed)
        self.assertEqual(json.loads(decision.read_bytes()), verdict)
        self.assertEqual(f.host.view(gid)["development"]["original"], ASK)
        self.assertFalse((self.folder/"acceptance.json").exists())
        self.assertEqual(self.remaining(), 0)


class Admission(unittest.TestCase):
    def test_download_paths_fit(self):
        from . import project_jobs, text_scope
        from .project_sources import safe_path
        from batch2_protocol import Refusal
        for n in (212, 213, 230):
            path = "a"*(n-4) + ".txt"
            with self.subTest(length=n):
                try:
                    text_scope.plan(ASK, {path: "云朵".encode()})
                except text_scope.NotApplicable:
                    self.assertGreater(n, 212)
                    continue
                job = dict(op="replace", output="candidate/"+path)
                artifact = project_jobs.run_for("ref", "digest", "g-1234567890", job)["outputs"][0]
                try:
                    safe_path(artifact)
                except Refusal as error:
                    self.fail(f"admitted {n} chars, download {len(artifact)} chars: {error}")


class JsonRules(unittest.TestCase):
    def test_escape_lookalike(self):
        from . import text_scope
        # U+0031 decodes to 1. Changing its final digit to 2 gives U+0032.
        # Equal counts and equal decoded results cannot establish literal edits.
        raw = {"quantity.json": b'{"value":"\\u0031"}'}
        changed = {"quantity.json": b'{"value":"\\u0032"}'}
        text = '把“1”改成“2”'
        with self.assertRaises(ValueError):
            text_audit.audit(text, raw, changed)
        with self.assertRaises(text_scope.NotApplicable):
            text_scope.plan(text, raw)


class Packet(unittest.TestCase):
    def test_encoded_edits_fit_before_debit(self):
        """Check a pair exactly at both byte caps, with no large files on disk."""
        from . import text_scope, work_order
        from .revision_edits import _edit
        original = b"x" + b'"' * ((2 << 20)-2) + b"x"
        files = {"a.txt": original, "b.txt": original}
        try:
            text_scope.plan('把“x”改为“y”', files)
        except text_scope.NotApplicable:
            return
        # Even the edits without any notes, envelope or signature must fit.
        before = original.decode()
        size = sum(len(work_order.encoded(_edit(path, before, before.replace("x", "y"))))
                   for path in files)
        self.assertLess(size, work_order.LIMIT)
